"""Comment- and string-safe Lean 4 scanner."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
import fnmatch
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
import unicodedata

DEFAULT_SKIP_DIRS = frozenset({".git", ".lake", "build", "__pycache__"})

DECLARATION_KEYWORDS = ("theorem", "lemma", "def", "instance")
ISSUE_KEYWORDS = ("sorry", "admit", "native_decide", "axiom")
_ALL_KEYWORDS_RE = re.compile(
    r"\b(" + "|".join(DECLARATION_KEYWORDS + ISSUE_KEYWORDS) + r")\b"
)


@dataclass(frozen=True)
class Occurrence:
    """A single tracked incomplete/assumption occurrence in a Lean file."""

    kind: str
    line: int
    column: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "line": self.line,
            "column": self.column,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Occurrence":
        return cls(
            kind=str(data["kind"]),
            line=int(data["line"]),
            column=int(data["column"]),
        )


@dataclass
class FileScanResult:
    """Scan metrics for a single Lean file."""

    path: str
    declarations: int = 0
    declaration_breakdown: Dict[str, int] = field(
        default_factory=lambda: {kw: 0 for kw in DECLARATION_KEYWORDS}
    )
    sorry_count: int = 0
    admit_count: int = 0
    native_decide_count: int = 0
    axiom_count: int = 0
    occurrences: List[Occurrence] = field(default_factory=list)

    @property
    def issue_count(self) -> int:
        return (
            self.sorry_count
            + self.admit_count
            + self.native_decide_count
            + self.axiom_count
        )

    @property
    def completion_pct(self) -> float:
        return compute_completion_pct(self.declarations, self.issue_count)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "declarations": self.declarations,
            "declaration_breakdown": dict(self.declaration_breakdown),
            "sorry_count": self.sorry_count,
            "admit_count": self.admit_count,
            "native_decide_count": self.native_decide_count,
            "axiom_count": self.axiom_count,
            "issue_count": self.issue_count,
            "completion_pct": self.completion_pct,
            "occurrences": [occ.to_dict() for occ in self.occurrences],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FileScanResult":
        raw_breakdown = data.get("declaration_breakdown") or {}
        breakdown = {kw: int(raw_breakdown.get(kw, 0)) for kw in DECLARATION_KEYWORDS}
        occurrences = [
            Occurrence.from_dict(item) for item in data.get("occurrences", [])
        ]
        return cls(
            path=str(data["path"]),
            declarations=int(data.get("declarations", 0)),
            declaration_breakdown=breakdown,
            sorry_count=int(data.get("sorry_count", 0)),
            admit_count=int(data.get("admit_count", 0)),
            native_decide_count=int(data.get("native_decide_count", 0)),
            axiom_count=int(data.get("axiom_count", 0)),
            occurrences=occurrences,
        )


@dataclass
class ScanResult:
    """Aggregated scan metrics across a Lean project or file."""

    root: str
    files: List[FileScanResult] = field(default_factory=list)

    @property
    def files_scanned(self) -> int:
        return len(self.files)

    @property
    def declarations(self) -> int:
        return sum(f.declarations for f in self.files)

    @property
    def sorry_count(self) -> int:
        return sum(f.sorry_count for f in self.files)

    @property
    def admit_count(self) -> int:
        return sum(f.admit_count for f in self.files)

    @property
    def native_decide_count(self) -> int:
        return sum(f.native_decide_count for f in self.files)

    @property
    def axiom_count(self) -> int:
        return sum(f.axiom_count for f in self.files)

    @property
    def issue_count(self) -> int:
        return (
            self.sorry_count
            + self.admit_count
            + self.native_decide_count
            + self.axiom_count
        )

    @property
    def completion_pct(self) -> float:
        return compute_completion_pct(self.declarations, self.issue_count)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root": self.root,
            "files_scanned": self.files_scanned,
            "declarations": self.declarations,
            "sorry_count": self.sorry_count,
            "admit_count": self.admit_count,
            "native_decide_count": self.native_decide_count,
            "axiom_count": self.axiom_count,
            "issue_count": self.issue_count,
            "completion_pct": self.completion_pct,
            "files": [f.to_dict() for f in self.files],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanResult":
        files = [FileScanResult.from_dict(item) for item in data.get("files", [])]
        return cls(root=str(data.get("root", ".")), files=files)


def compute_completion_pct(declarations: int, issue_count: int) -> float:
    """Compute bounded completion percentage in [0.0, 100.0]."""
    if issue_count <= 0:
        return 100.0
    if declarations <= 0:
        return 0.0
    completed = max(0, declarations - issue_count)
    return round((completed / declarations) * 100.0, 2)


def _is_ident_char(ch: str) -> bool:
    if not ch:
        return False
    if ch.isalnum() or ch in "_'?!":
        return True
    return unicodedata.category(ch) in ("No", "Lm", "Mn", "Mc")


def strip_comments_and_strings(source: str) -> str:
    """Return source with comments, strings, char literals, and quoted names blanked.

    Newlines are preserved in exact positions so line and column offsets remain
    identical to the original source text.
    """
    out: List[str] = []
    n = len(source)
    i = 0
    comment_depth = 0

    while i < n:
        ch = source[i]

        if comment_depth > 0:
            if ch == "/" and i + 1 < n and source[i + 1] == "-":
                comment_depth += 1
                out.append("  ")
                i += 2
            elif ch == "-" and i + 1 < n and source[i + 1] == "/":
                comment_depth -= 1
                out.append("  ")
                i += 2
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
            continue

        # Line comment: -- ...
        if ch == "-" and i + 1 < n and source[i + 1] == "-":
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Block comment start: /- ... -/ (supports nesting)
        if ch == "/" and i + 1 < n and source[i + 1] == "-":
            comment_depth = 1
            out.append("  ")
            i += 2
            continue

        # Lean 4 raw string literal: r#+"..."#+
        if ch == "r" and (i == 0 or not _is_ident_char(source[i - 1])):
            k = 0
            j = i + 1
            while j < n and source[j] == "#":
                k += 1
                j += 1
            if k >= 1 and j < n and source[j] == '"':
                out.append(" " * (k + 2))
                i = j + 1
                closing = '"' + ("#" * k)
                closing_len = k + 1
                while i < n:
                    if source.startswith(closing, i):
                        out.append(" " * closing_len)
                        i += closing_len
                        break
                    if source[i] == "\n":
                        out.append("\n")
                    else:
                        out.append(" ")
                    i += 1
                continue

        # Standard string literal: "..."
        if ch == '"':
            out.append(" ")
            i += 1
            while i < n:
                cur = source[i]
                if cur == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    out.append(" ")
                    out.append("\n" if nxt == "\n" else " ")
                    i += 2
                elif cur == '"':
                    out.append(" ")
                    i += 1
                    break
                elif cur == "\n":
                    out.append("\n")
                    i += 1
                else:
                    out.append(" ")
                    i += 1
            continue

        # Guillemet-quoted identifier: «...»
        if ch == "«":
            out.append(" ")
            i += 1
            while i < n:
                cur = source[i]
                if cur == "»":
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if cur == "\n" else " ")
                i += 1
            continue

        # Character literal: 'a', '\n', '\'', '"' (only when not trailing an identifier)
        if ch == "'" and (i == 0 or not _is_ident_char(source[i - 1])):
            if i + 1 < n and source[i + 1] == "\\":
                # Escaped character literal on the same line, e.g. '\n', '\'', '\x41'
                limit = min(n, i + 14)
                j = i + 3
                matched_end = -1
                while j < limit:
                    if source[j] == "\n":
                        break
                    if source[j] == "'":
                        matched_end = j + 1
                        break
                    j += 1
                if matched_end != -1 and source[i + 2] != "\n":
                    out.append(" " * (matched_end - i))
                    i = matched_end
                    continue
            elif i + 2 < n and source[i + 1] not in ("'", "\n") and source[i + 2] == "'":
                out.append("   ")
                i += 3
                continue

        out.append(ch)
        i += 1

    return "".join(out)


def _line_starts(text: str) -> List[int]:
    starts = [0]
    idx = text.find("\n")
    while idx != -1:
        starts.append(idx + 1)
        idx = text.find("\n", idx + 1)
    return starts


def scan_source(source: str, path: str = "<memory>") -> FileScanResult:
    """Scan Lean 4 source text and return declaration and issue metrics."""
    cleaned = strip_comments_and_strings(source)
    starts = _line_starts(cleaned)
    n = len(cleaned)

    breakdown: Dict[str, int] = {kw: 0 for kw in DECLARATION_KEYWORDS}
    issue_counts: Dict[str, int] = {kw: 0 for kw in ISSUE_KEYWORDS}
    occurrences: List[Occurrence] = []

    for match in _ALL_KEYWORDS_RE.finditer(cleaned):
        start, end = match.span()
        prev_ch = cleaned[start - 1] if start > 0 else ""
        next_ch = cleaned[end] if end < n else ""

        if prev_ch == "." or _is_ident_char(prev_ch) or _is_ident_char(next_ch):
            continue

        kw = match.group(1)
        if kw in breakdown:
            breakdown[kw] += 1
        else:
            line_idx = bisect_right(starts, start) - 1
            line_no = line_idx + 1
            col_no = (start - starts[line_idx]) + 1
            issue_counts[kw] += 1
            occurrences.append(Occurrence(kind=kw, line=line_no, column=col_no))

    return FileScanResult(
        path=path,
        declarations=sum(breakdown.values()),
        declaration_breakdown=breakdown,
        sorry_count=issue_counts["sorry"],
        admit_count=issue_counts["admit"],
        native_decide_count=issue_counts["native_decide"],
        axiom_count=issue_counts["axiom"],
        occurrences=occurrences,
    )


def is_ignored_path(
    rel_path: str,
    ignore_patterns: Sequence[str] = (),
    skip_dirs: Iterable[str] = DEFAULT_SKIP_DIRS,
) -> bool:
    """Return True if a relative POSIX path should be skipped."""
    posix = PurePosixPath(rel_path).as_posix().lstrip("./")
    parts = PurePosixPath(posix).parts
    skip_set = set(skip_dirs)
    if any(part in skip_set for part in parts[:-1]):
        return True
    if parts and parts[0] in skip_set:
        return True

    basename = parts[-1] if parts else posix
    for raw_pattern in ignore_patterns:
        pattern = raw_pattern.strip()
        if not pattern:
            continue
        norm_pattern = pattern.replace("\\", "/").lstrip("./")
        if (
            posix == norm_pattern
            or basename == norm_pattern
            or fnmatch.fnmatch(posix, norm_pattern)
            or fnmatch.fnmatch(basename, norm_pattern)
        ):
            return True
    return False


def scan_path(
    target: str | Path,
    ignore_files: Sequence[str] = (),
    skip_dirs: Iterable[str] = DEFAULT_SKIP_DIRS,
) -> ScanResult:
    """Scan a Lean file or directory tree recursively."""
    root = Path(target)
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {target}")

    if root.is_file():
        rel = root.name
        if is_ignored_path(rel, ignore_files, skip_dirs):
            return ScanResult(root=str(root), files=[])
        text = root.read_text(encoding="utf-8", errors="replace")
        return ScanResult(root=str(root), files=[scan_source(text, path=rel)])

    skip_set = set(skip_dirs)
    file_results: List[FileScanResult] = []
    discovered: List[Tuple[str, Path]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_set)
        for filename in sorted(filenames):
            if not filename.endswith(".lean"):
                continue
            full_path = Path(dirpath) / filename
            rel_posix = full_path.relative_to(root).as_posix()
            if is_ignored_path(rel_posix, ignore_files, skip_set):
                continue
            discovered.append((rel_posix, full_path))

    discovered.sort(key=lambda item: item[0])
    for rel_posix, full_path in discovered:
        text = full_path.read_text(encoding="utf-8", errors="replace")
        file_results.append(scan_source(text, path=rel_posix))

    return ScanResult(root=str(root), files=file_results)
