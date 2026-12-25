"""Read-only git history burndown collector for Lean 4 repositories."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .scanner import (
    DEFAULT_SKIP_DIRS,
    FileScanResult,
    ScanResult,
    compute_completion_pct,
    is_ignored_path,
    scan_source,
)


@dataclass(frozen=True)
class HistoryEntry:
    """Scan summary for a single git commit."""

    commit: str
    full_commit: str
    date: str
    subject: str
    files_scanned: int
    declarations: int
    sorry_count: int
    admit_count: int
    native_decide_count: int
    axiom_count: int
    issue_count: int
    completion_pct: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "commit": self.commit,
            "full_commit": self.full_commit,
            "date": self.date,
            "subject": self.subject,
            "files_scanned": self.files_scanned,
            "declarations": self.declarations,
            "sorry_count": self.sorry_count,
            "admit_count": self.admit_count,
            "native_decide_count": self.native_decide_count,
            "axiom_count": self.axiom_count,
            "issue_count": self.issue_count,
            "completion_pct": self.completion_pct,
        }


@dataclass
class HistoryResult:
    """Burndown series across git commits (chronological: oldest to newest)."""

    repo_root: str
    limit: int
    entries: List[HistoryEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "repo_root": self.repo_root,
            "limit": self.limit,
            "commits_analyzed": len(self.entries),
            "entries": [entry.to_dict() for entry in self.entries],
        }


def _run_git(
    repo_dir: Path, args: Sequence[str], check: bool = True
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        check=check,
    )


def _resolve_git_root_and_prefix(target: Path) -> Tuple[Path, str]:
    probe = target if target.is_dir() else target.parent
    if not probe.exists():
        raise FileNotFoundError(f"Path does not exist: {target}")

    top_proc = _run_git(probe, ["rev-parse", "--show-toplevel"], check=False)
    if top_proc.returncode != 0:
        err = top_proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"Not a git repository: {target} ({err})")

    toplevel = Path(top_proc.stdout.decode("utf-8").strip()).resolve()
    resolved_target = target.resolve()
    try:
        rel = resolved_target.relative_to(toplevel).as_posix()
    except ValueError:
        rel = ""
    if rel == ".":
        rel = ""
    return toplevel, rel


def _batch_read_blobs(
    toplevel: Path, shas: Sequence[str]
) -> Dict[str, str]:
    """Read multiple git blob objects via `git cat-file --batch`."""
    if not shas:
        return {}
    stdin_bytes = ("\n".join(shas) + "\n").encode("utf-8")
    proc = subprocess.run(
        ["git", "-C", str(toplevel), "cat-file", "--batch"],
        input=stdin_bytes,
        capture_output=True,
        check=True,
    )
    raw = proc.stdout
    pos = 0
    total = len(raw)
    result: Dict[str, str] = {}

    while pos < total:
        nl = raw.find(b"\n", pos)
        if nl == -1:
            break
        header = raw[pos:nl].decode("utf-8", errors="replace")
        pos = nl + 1
        parts = header.split()
        if len(parts) < 3 or parts[1] == "missing":
            continue
        sha, _obj_type, size_str = parts[0], parts[1], parts[2]
        size = int(size_str)
        content = raw[pos : pos + size]
        pos += size
        if pos < total and raw[pos : pos + 1] == b"\n":
            pos += 1
        result[sha] = content.decode("utf-8", errors="replace")

    return result


def _list_tree_lean_blobs(
    toplevel: Path, rev: str, subpath: str = ""
) -> List[Tuple[str, str]]:
    """Return sorted list of (rel_posix_path, blob_sha) for .lean files at rev."""
    args: List[str] = ["ls-tree", "-r", "-z", rev]
    if subpath:
        args.extend(["--", subpath])
    proc = _run_git(toplevel, args, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"Failed to read git tree at {rev}: {err}")

    items: List[Tuple[str, str]] = []
    for record in proc.stdout.split(b"\x00"):
        if not record:
            continue
        meta, _, path_bytes = record.partition(b"\t")
        if not path_bytes:
            continue
        meta_parts = meta.decode("utf-8", errors="replace").split()
        if len(meta_parts) < 3 or meta_parts[1] != "blob":
            continue
        blob_sha = meta_parts[2]
        full_rel = path_bytes.decode("utf-8", errors="replace")
        if not full_rel.endswith(".lean"):
            continue
        if subpath and full_rel.startswith(subpath.rstrip("/") + "/"):
            display_rel = full_rel[len(subpath.rstrip("/")) + 1 :]
        elif subpath and full_rel == subpath:
            display_rel = PurePosixPath(full_rel).name
        else:
            display_rel = full_rel
        items.append((display_rel, blob_sha))

    items.sort(key=lambda pair: pair[0])
    return items


def scan_git_revision(
    repo_path: str | Path,
    rev: str,
    ignore_files: Sequence[str] = (),
) -> ScanResult:
    """Scan all tracked .lean files at a given git revision (read-only)."""
    target = Path(repo_path)
    toplevel, subpath = _resolve_git_root_and_prefix(target)

    verify = _run_git(toplevel, ["rev-parse", "--verify", f"{rev}^{{commit}}"], check=False)
    if verify.returncode != 0:
        # Also allow tree-ish like HEAD^{tree} or tag
        verify_tree = _run_git(toplevel, ["rev-parse", "--verify", f"{rev}^{{tree}}"], check=False)
        if verify_tree.returncode != 0:
            raise ValueError(f"Unknown git revision: {rev}")

    blobs = _list_tree_lean_blobs(toplevel, rev, subpath=subpath)
    filtered = [
        (rel, sha)
        for rel, sha in blobs
        if not is_ignored_path(rel, ignore_files, DEFAULT_SKIP_DIRS)
    ]

    unique_shas = sorted({sha for _, sha in filtered})
    contents = _batch_read_blobs(toplevel, unique_shas)
    files: List[FileScanResult] = []
    for rel, sha in filtered:
        source = contents.get(sha, "")
        files.append(scan_source(source, path=rel))

    return ScanResult(root=f"{toplevel}@{rev}", files=files)


def collect_history(
    repo_path: str | Path = ".",
    limit: int = 20,
    ignore_files: Sequence[str] = (),
) -> HistoryResult:
    """Collect a chronological Lean burndown series from local git history."""
    if limit <= 0:
        raise ValueError("--limit must be a positive integer")

    target = Path(repo_path)
    toplevel, subpath = _resolve_git_root_and_prefix(target)

    log_args = ["log", f"-n{limit}", "--format=%H%x09%cI%x09%s"]
    if subpath:
        log_args.extend(["--", subpath])

    log_proc = _run_git(toplevel, log_args, check=False)
    if log_proc.returncode != 0:
        err = log_proc.stderr.decode("utf-8", errors="replace").lower()
        if "does not have any commits yet" in err or "unknown revision" in err:
            return HistoryResult(repo_root=str(toplevel), limit=limit, entries=[])
        raise ValueError(f"git log failed: {err.strip()}")

    raw_lines = [
        line
        for line in log_proc.stdout.decode("utf-8", errors="replace").splitlines()
        if line.strip()
    ]
    if not raw_lines:
        return HistoryResult(repo_root=str(toplevel), limit=limit, entries=[])

    # Chronological order: oldest -> newest
    commits: List[Tuple[str, str, str]] = []
    for line in reversed(raw_lines):
        parts = line.split("\t", 2)
        sha = parts[0]
        date = parts[1] if len(parts) > 1 else ""
        subject = parts[2] if len(parts) > 2 else ""
        commits.append((sha, date, subject))

    # Cache parsed file metrics per blob SHA so unchanged files aren't re-scanned
    blob_cache: Dict[str, FileScanResult] = {}
    commit_trees: List[Tuple[str, str, str, List[Tuple[str, str]]]] = []
    missing_shas: List[str] = []
    seen_missing = set()

    for sha, date, subject in commits:
        blobs = _list_tree_lean_blobs(toplevel, sha, subpath=subpath)
        filtered = [
            (rel, bsha)
            for rel, bsha in blobs
            if not is_ignored_path(rel, ignore_files, DEFAULT_SKIP_DIRS)
        ]
        commit_trees.append((sha, date, subject, filtered))
        for _, bsha in filtered:
            if bsha not in blob_cache and bsha not in seen_missing:
                seen_missing.add(bsha)
                missing_shas.append(bsha)

    if missing_shas:
        raw_blobs = _batch_read_blobs(toplevel, missing_shas)
        for bsha, text in raw_blobs.items():
            blob_cache[bsha] = scan_source(text, path=bsha)

    entries: List[HistoryEntry] = []
    for sha, date, subject, filtered in commit_trees:
        decls = 0
        sorries = 0
        admits = 0
        native_decides = 0
        axioms = 0
        for _, bsha in filtered:
            res = blob_cache.get(bsha)
            if res is None:
                continue
            decls += res.declarations
            sorries += res.sorry_count
            admits += res.admit_count
            native_decides += res.native_decide_count
            axioms += res.axiom_count

        issues = sorries + admits + native_decides + axioms
        entries.append(
            HistoryEntry(
                commit=sha[:7],
                full_commit=sha,
                date=date,
                subject=subject,
                files_scanned=len(filtered),
                declarations=decls,
                sorry_count=sorries,
                admit_count=admits,
                native_decide_count=native_decides,
                axiom_count=axioms,
                issue_count=issues,
                completion_pct=compute_completion_pct(decls, issues),
            )
        )

    return HistoryResult(repo_root=str(toplevel), limit=limit, entries=entries)
