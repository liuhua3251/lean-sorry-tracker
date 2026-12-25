"""lean-sorry-tracker: Track Lean 4 sorry/admit/native_decide/axiom progress."""

from __future__ import annotations

__version__ = "0.1.0"
__author__ = "liuhua"

from .delta import DeltaResult, FileDelta, compute_delta, load_snapshot
from .history import HistoryEntry, HistoryResult, collect_history
from .scanner import (
    DEFAULT_SKIP_DIRS,
    FileScanResult,
    Occurrence,
    ScanResult,
    is_ignored_path,
    scan_path,
    scan_source,
    strip_comments_and_strings,
)

__all__ = [
    "__version__",
    "__author__",
    "DEFAULT_SKIP_DIRS",
    "Occurrence",
    "FileScanResult",
    "ScanResult",
    "DeltaResult",
    "FileDelta",
    "HistoryEntry",
    "HistoryResult",
    "strip_comments_and_strings",
    "is_ignored_path",
    "scan_source",
    "scan_path",
    "collect_history",
    "load_snapshot",
    "compute_delta",
]
