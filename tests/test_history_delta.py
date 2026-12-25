"""Unit tests for lean_sorry_tracker.history and lean_sorry_tracker.delta."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from lean_sorry_tracker.delta import compute_delta, load_snapshot
from lean_sorry_tracker.history import collect_history
from lean_sorry_tracker.scanner import scan_path


def _git(repo: Path, *args: str, env_extra: dict | None = None) -> str:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return proc.stdout.strip()


class HistoryAndDeltaTests(unittest.TestCase):
    def _make_temp_repo(self, root: Path) -> None:
        _git(root, "init")
        (root / "Proofs.lean").write_text(
            "theorem t1 : True := by sorry\n"
            "theorem t2 : True := by admit\n"
            "axiom ax1 : True\n"
            "theorem t3 : True := by trivial\n",
            encoding="utf-8",
        )
        (root / "Challenge.lean").write_text(
            "theorem c1 : False := by sorry\n",
            encoding="utf-8",
        )
        _git(root, "add", ".")
        _git(
            root,
            "commit",
            "-m",
            "commit 1",
            env_extra={
                "GIT_AUTHOR_DATE": "2026-01-01T10:00:00Z",
                "GIT_COMMITTER_DATE": "2026-01-01T10:00:00Z",
            },
        )

        (root / "Proofs.lean").write_text(
            "theorem t1 : True := by trivial\n"
            "theorem t2 : True := by admit\n"
            "axiom ax1 : True\n"
            "theorem t3 : True := by trivial\n",
            encoding="utf-8",
        )
        _git(root, "add", ".")
        _git(
            root,
            "commit",
            "-m",
            "commit 2",
            env_extra={
                "GIT_AUTHOR_DATE": "2026-01-02T10:00:00Z",
                "GIT_COMMITTER_DATE": "2026-01-02T10:00:00Z",
            },
        )

        (root / "Proofs.lean").write_text(
            "theorem t1 : True := by trivial\n"
            "theorem t2 : True := by trivial\n"
            "theorem t3 : True := by trivial\n",
            encoding="utf-8",
        )
        _git(root, "add", ".")
        _git(
            root,
            "commit",
            "-m",
            "commit 3",
            env_extra={
                "GIT_AUTHOR_DATE": "2026-01-03T10:00:00Z",
                "GIT_COMMITTER_DATE": "2026-01-03T10:00:00Z",
            },
        )

    def test_git_history_burndown_chronological_and_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._make_temp_repo(repo)

            hist = collect_history(repo, limit=10, ignore_files=["Challenge.lean"])
            self.assertEqual(len(hist.entries), 3)
            # Chronological: oldest to newest
            self.assertEqual(
                [e.sorry_count for e in hist.entries],
                [1, 0, 0],
            )
            self.assertEqual(
                [e.admit_count for e in hist.entries],
                [1, 1, 0],
            )
            self.assertEqual(
                [e.axiom_count for e in hist.entries],
                [1, 1, 0],
            )
            self.assertEqual(hist.entries[0].completion_pct, 0.0)
            self.assertEqual(hist.entries[1].completion_pct, 33.33)
            self.assertEqual(hist.entries[2].completion_pct, 100.0)
            self.assertTrue(hist.entries[0].date.startswith("2026-01-01"))

            limited = collect_history(repo, limit=2, ignore_files=["Challenge.lean"])
            self.assertEqual(len(limited.entries), 2)
            self.assertEqual(limited.entries[0].subject, "commit 2")
            self.assertEqual(limited.entries[1].subject, "commit 3")

    def test_history_empty_repo_and_non_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            non_repo = Path(tmp) / "plain"
            non_repo.mkdir()
            with self.assertRaises(ValueError):
                collect_history(non_repo)

            empty_repo = Path(tmp) / "empty"
            empty_repo.mkdir()
            _git(empty_repo, "init")
            hist = collect_history(empty_repo)
            self.assertEqual(hist.entries, [])

    def test_delta_dirs_and_json_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp) / "base"
            head_dir = Path(tmp) / "head"
            base_dir.mkdir()
            head_dir.mkdir()

            (base_dir / "A.lean").write_text(
                "theorem a1 : True := by sorry\n"
                "theorem a2 : True := by trivial\n",
                encoding="utf-8",
            )
            (base_dir / "Removed.lean").write_text(
                "theorem r1 : True := by admit\n",
                encoding="utf-8",
            )

            (head_dir / "A.lean").write_text(
                "theorem a1 : True := by trivial\n"
                "theorem a2 : True := by native_decide\n",
                encoding="utf-8",
            )
            (head_dir / "New.lean").write_text(
                "theorem n1 : True := by sorry\n"
                "axiom ax : False\n",
                encoding="utf-8",
            )

            base_scan = scan_path(base_dir)
            report_json = Path(tmp) / "base.json"
            report_json.write_text(json.dumps(base_scan.to_dict()), encoding="utf-8")

            loaded_base = load_snapshot(report_json)
            loaded_head = load_snapshot(head_dir)
            delta = compute_delta(loaded_base, loaded_head, "base.json", "head")

            self.assertEqual(delta.sorry_delta, 0)
            self.assertEqual(delta.admit_delta, -1)
            self.assertEqual(delta.native_decide_delta, 1)
            self.assertEqual(delta.axiom_delta, 1)
            self.assertEqual(delta.issue_delta, 1)
            self.assertTrue(delta.has_increase)
            self.assertEqual(delta.added["total"], 3)  # New.lean (+sorry, +axiom) + A.lean (+native_decide)
            self.assertEqual(delta.removed["total"], 2)  # A.lean (-sorry) + Removed.lean (-admit)
            statuses = {d.path: d.status for d in delta.file_diffs}
            self.assertEqual(statuses["A.lean"], "modified")
            self.assertEqual(statuses["New.lean"], "added")
            self.assertEqual(statuses["Removed.lean"], "removed")

    def test_delta_no_increase(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp) / "base"
            head_dir = Path(tmp) / "head"
            base_dir.mkdir()
            head_dir.mkdir()
            (base_dir / "Main.lean").write_text("theorem t : True := by sorry\n", encoding="utf-8")
            (head_dir / "Main.lean").write_text("theorem t : True := by trivial\n", encoding="utf-8")
            delta = compute_delta(scan_path(base_dir), scan_path(head_dir))
            self.assertFalse(delta.has_increase)
            self.assertEqual(delta.issue_delta, -1)
            self.assertEqual(delta.removed["sorry"], 1)

    def test_delta_git_revisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._make_temp_repo(repo)
            old_cwd = os.getcwd()
            os.chdir(repo)
            try:
                base_scan = load_snapshot("HEAD~2", ignore_files=["Challenge.lean"])
                head_scan = load_snapshot("HEAD", ignore_files=["Challenge.lean"])
            finally:
                os.chdir(old_cwd)
            delta = compute_delta(base_scan, head_scan, "HEAD~2", "HEAD")
            self.assertFalse(delta.has_increase)
            self.assertEqual(delta.sorry_delta, -1)
            self.assertEqual(delta.admit_delta, -1)
            self.assertEqual(delta.axiom_delta, -1)

    def test_history_subdirectory_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")
            (repo / "Root.lean").write_text("theorem r : True := by sorry\n", encoding="utf-8")
            sub = repo / "Sub"
            sub.mkdir()
            (sub / "Mod.lean").write_text("theorem s : True := by trivial\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            hist = collect_history(sub, limit=5)
            self.assertEqual(len(hist.entries), 1)
            self.assertEqual(hist.entries[0].files_scanned, 1)
            self.assertEqual(hist.entries[0].sorry_count, 0)
            self.assertEqual(hist.entries[0].completion_pct, 100.0)

    def test_history_invalid_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                collect_history(tmp, limit=0)

    def test_load_snapshot_invalid_json_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_json = Path(tmp) / "bad.json"
            bad_json.write_text('{"not_files": []}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_snapshot(bad_json)
            with self.assertRaises(FileNotFoundError):
                load_snapshot(Path(tmp) / "missing_target_xyz")


if __name__ == "__main__":
    unittest.main()
