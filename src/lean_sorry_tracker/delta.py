"""Snapshot comparison and delta calculation for Lean 4 scans."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, List, Sequence

from .history import scan_git_revision
from .scanner import FileScanResult, Occurrence, ScanResult, scan_path


@dataclass
class FileDelta:
    """Per-file differences between BASE and HEAD."""

    path: str
    status: str  # "added" | "removed" | "modified" | "unchanged"
    base_declarations: int
    head_declarations: int
    base_sorry: int
    head_sorry: int
    base_admit: int
    head_admit: int
    base_native_decide: int
    head_native_decide: int
    base_axiom: int
    head_axiom: int
    base_completion_pct: float
    head_completion_pct: float
    head_occurrences: List[Occurrence] = field(default_factory=list)

    @property
    def declarations_delta(self) -> int:
        return self.head_declarations - self.base_declarations

    @property
    def sorry_delta(self) -> int:
        return self.head_sorry - self.base_sorry

    @property
    def admit_delta(self) -> int:
        return self.head_admit - self.base_admit

    @property
    def native_decide_delta(self) -> int:
        return self.head_native_decide - self.base_native_decide

    @property
    def axiom_delta(self) -> int:
        return self.head_axiom - self.base_axiom

    @property
    def base_issues(self) -> int:
        return (
            self.base_sorry
            + self.base_admit
            + self.base_native_decide
            + self.base_axiom
        )

    @property
    def head_issues(self) -> int:
        return (
            self.head_sorry
            + self.head_admit
            + self.head_native_decide
            + self.head_axiom
        )

    @property
    def issue_delta(self) -> int:
        return self.head_issues - self.base_issues

    @property
    def completion_pct_delta(self) -> float:
        return round(self.head_completion_pct - self.base_completion_pct, 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "status": self.status,
            "declarations": {
                "base": self.base_declarations,
                "head": self.head_declarations,
                "delta": self.declarations_delta,
            },
            "sorry": {
                "base": self.base_sorry,
                "head": self.head_sorry,
                "delta": self.sorry_delta,
            },
            "admit": {
                "base": self.base_admit,
                "head": self.head_admit,
                "delta": self.admit_delta,
            },
            "native_decide": {
                "base": self.base_native_decide,
                "head": self.head_native_decide,
                "delta": self.native_decide_delta,
            },
            "axiom": {
                "base": self.base_axiom,
                "head": self.head_axiom,
                "delta": self.axiom_delta,
            },
            "issues": {
                "base": self.base_issues,
                "head": self.head_issues,
                "delta": self.issue_delta,
            },
            "completion_pct": {
                "base": self.base_completion_pct,
                "head": self.head_completion_pct,
                "delta": self.completion_pct_delta,
            },
        }


@dataclass
class DeltaResult:
    """Comparison summary between two ScanResult snapshots."""

    base_label: str
    head_label: str
    base: ScanResult
    head: ScanResult
    file_diffs: List[FileDelta] = field(default_factory=list)
    unchanged_files: int = 0

    @property
    def sorry_delta(self) -> int:
        return self.head.sorry_count - self.base.sorry_count

    @property
    def admit_delta(self) -> int:
        return self.head.admit_count - self.base.admit_count

    @property
    def native_decide_delta(self) -> int:
        return self.head.native_decide_count - self.base.native_decide_count

    @property
    def axiom_delta(self) -> int:
        return self.head.axiom_count - self.base.axiom_count

    @property
    def issue_delta(self) -> int:
        return self.head.issue_count - self.base.issue_count

    @property
    def declarations_delta(self) -> int:
        return self.head.declarations - self.base.declarations

    @property
    def completion_pct_delta(self) -> float:
        return round(self.head.completion_pct - self.base.completion_pct, 2)

    @property
    def added(self) -> Dict[str, int]:
        sorry_add = sum(max(0, d.sorry_delta) for d in self.file_diffs)
        admit_add = sum(max(0, d.admit_delta) for d in self.file_diffs)
        native_add = sum(max(0, d.native_decide_delta) for d in self.file_diffs)
        axiom_add = sum(max(0, d.axiom_delta) for d in self.file_diffs)
        return {
            "sorry": sorry_add,
            "admit": admit_add,
            "native_decide": native_add,
            "axiom": axiom_add,
            "total": sorry_add + admit_add + native_add + axiom_add,
        }

    @property
    def removed(self) -> Dict[str, int]:
        sorry_rem = sum(max(0, -d.sorry_delta) for d in self.file_diffs)
        admit_rem = sum(max(0, -d.admit_delta) for d in self.file_diffs)
        native_rem = sum(max(0, -d.native_decide_delta) for d in self.file_diffs)
        axiom_rem = sum(max(0, -d.axiom_delta) for d in self.file_diffs)
        return {
            "sorry": sorry_rem,
            "admit": admit_rem,
            "native_decide": native_rem,
            "axiom": axiom_rem,
            "total": sorry_rem + admit_rem + native_rem + axiom_rem,
        }

    @property
    def has_increase(self) -> bool:
        return self.issue_delta > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "base": self.base_label,
            "head": self.head_label,
            "has_increase": self.has_increase,
            "summary": {
                "declarations": {
                    "base": self.base.declarations,
                    "head": self.head.declarations,
                    "delta": self.declarations_delta,
                },
                "sorry": {
                    "base": self.base.sorry_count,
                    "head": self.head.sorry_count,
                    "delta": self.sorry_delta,
                },
                "admit": {
                    "base": self.base.admit_count,
                    "head": self.head.admit_count,
                    "delta": self.admit_delta,
                },
                "native_decide": {
                    "base": self.base.native_decide_count,
                    "head": self.head.native_decide_count,
                    "delta": self.native_decide_delta,
                },
                "axiom": {
                    "base": self.base.axiom_count,
                    "head": self.head.axiom_count,
                    "delta": self.axiom_delta,
                },
                "issues": {
                    "base": self.base.issue_count,
                    "head": self.head.issue_count,
                    "delta": self.issue_delta,
                },
                "completion_pct": {
                    "base": self.base.completion_pct,
                    "head": self.head.completion_pct,
                    "delta": self.completion_pct_delta,
                },
            },
            "added": self.added,
            "removed": self.removed,
            "unchanged_files": self.unchanged_files,
            "file_diffs": [diff.to_dict() for diff in self.file_diffs],
        }


def load_snapshot(
    target: str | Path,
    ignore_files: Sequence[str] = (),
) -> ScanResult:
    """Load a snapshot from a JSON report, a directory/file path, or a git revision."""
    path = Path(target)
    if path.exists():
        if path.is_file() and path.suffix.lower() == ".json":
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or "files" not in raw:
                raise ValueError(f"Invalid scan JSON report: {target}")
            return ScanResult.from_dict(raw)
        return scan_path(path, ignore_files=ignore_files)

    # Fallback: try treating target as a git revision in current directory
    try:
        return scan_git_revision(".", str(target), ignore_files=ignore_files)
    except ValueError as exc:
        raise FileNotFoundError(
            f"Snapshot target '{target}' is neither an existing path/JSON file nor a valid git revision"
        ) from exc


def compute_delta(
    base: ScanResult,
    head: ScanResult,
    base_label: str = "",
    head_label: str = "",
) -> DeltaResult:
    """Compute per-file and aggregate deltas between BASE and HEAD scans."""
    base_map: Dict[str, FileScanResult] = {f.path: f for f in base.files}
    head_map: Dict[str, FileScanResult] = {f.path: f for f in head.files}
    all_paths = sorted(set(base_map.keys()) | set(head_map.keys()))

    file_diffs: List[FileDelta] = []
    unchanged = 0

    for rel_path in all_paths:
        b = base_map.get(rel_path)
        h = head_map.get(rel_path)

        if b is None and h is not None:
            status = "added"
        elif h is None and b is not None:
            status = "removed"
        else:
            assert b is not None and h is not None
            changed = (
                b.declarations != h.declarations
                or b.sorry_count != h.sorry_count
                or b.admit_count != h.admit_count
                or b.native_decide_count != h.native_decide_count
                or b.axiom_count != h.axiom_count
            )
            if not changed:
                unchanged += 1
                continue
            status = "modified"

        b_decls = b.declarations if b else 0
        h_decls = h.declarations if h else 0
        b_sorry = b.sorry_count if b else 0
        h_sorry = h.sorry_count if h else 0
        b_admit = b.admit_count if b else 0
        h_admit = h.admit_count if h else 0
        b_native = b.native_decide_count if b else 0
        h_native = h.native_decide_count if h else 0
        b_axiom = b.axiom_count if b else 0
        h_axiom = h.axiom_count if h else 0
        b_pct = b.completion_pct if b else 100.0
        h_pct = h.completion_pct if h else 100.0

        file_diffs.append(
            FileDelta(
                path=rel_path,
                status=status,
                base_declarations=b_decls,
                head_declarations=h_decls,
                base_sorry=b_sorry,
                head_sorry=h_sorry,
                base_admit=b_admit,
                head_admit=h_admit,
                base_native_decide=b_native,
                head_native_decide=h_native,
                base_axiom=b_axiom,
                head_axiom=h_axiom,
                base_completion_pct=b_pct,
                head_completion_pct=h_pct,
                head_occurrences=list(h.occurrences) if h else [],
            )
        )

    return DeltaResult(
        base_label=base_label or base.root,
        head_label=head_label or head.root,
        base=base,
        head=head,
        file_diffs=file_diffs,
        unchanged_files=unchanged,
    )
