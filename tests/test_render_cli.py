"""Unit tests for renderers, CLI flags, exit codes, and action.yml."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from lean_sorry_tracker import __version__
from lean_sorry_tracker.cli import main
from lean_sorry_tracker.render import render_badge_shields, render_badge_svg
from lean_sorry_tracker.scanner import scan_source


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class RenderAndCliTests(unittest.TestCase):
    def test_version_flag(self) -> None:
        proc = subprocess.run(
            ["python3", "-m", "lean_sorry_tracker", "--version"],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
            check=True,
        )
        self.assertIn(__version__, proc.stdout)
        self.assertIn("lean-sorry-tracker", proc.stdout)

    def test_scan_formats_and_non_tty_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Main.lean").write_text(
                "theorem t1 : True := by sorry\n"
                "theorem t2 : True := by trivial\n",
                encoding="utf-8",
            )
            code_tbl, out_tbl, _ = _run_cli(["scan", str(root), "--format", "table"])
            self.assertEqual(code_tbl, 0)
            self.assertIn("Main.lean", out_tbl)
            self.assertIn("TOTAL", out_tbl)
            self.assertNotIn("\x1b[", out_tbl)

            code_md, out_md, _ = _run_cli(["scan", str(root), "--format", "markdown"])
            self.assertEqual(code_md, 0)
            self.assertIn("| File |", out_md)
            self.assertIn("### Lean Sorry Tracker Scan", out_md)

            code_json, out_json, _ = _run_cli(["scan", str(root), "--json"])
            self.assertEqual(code_json, 0)
            payload = json.loads(out_json)
            self.assertEqual(payload["sorry_count"], 1)
            self.assertEqual(payload["declarations"], 2)
            self.assertEqual(payload["completion_pct"], 50.0)

    def test_github_annotations_and_step_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Foo.lean").write_text(
                "theorem t1 : True := by\n"
                "  sorry\n"
                "axiom ax : False\n",
                encoding="utf-8",
            )
            summary_file = root / "summary.md"
            old_env = os.environ.get("GITHUB_STEP_SUMMARY")
            os.environ["GITHUB_STEP_SUMMARY"] = str(summary_file)
            try:
                code, out, _ = _run_cli(
                    ["scan", str(root), "--github-annotations", "--step-summary"]
                )
            finally:
                if old_env is None:
                    os.environ.pop("GITHUB_STEP_SUMMARY", None)
                else:
                    os.environ["GITHUB_STEP_SUMMARY"] = old_env

            self.assertEqual(code, 0)
            self.assertIn("::warning file=Foo.lean,line=2,col=3::", out)
            self.assertIn("::warning file=Foo.lean,line=3,col=1::", out)
            summary_text = summary_file.read_text(encoding="utf-8")
            self.assertIn("### Lean Sorry Tracker Scan", summary_text)
            self.assertIn("Foo.lean", summary_text)

    def test_delta_cli_fail_on_increase_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            head_worse = Path(tmp) / "head_worse"
            head_better = Path(tmp) / "head_better"
            for d in (base, head_worse, head_better):
                d.mkdir()
            (base / "A.lean").write_text("theorem a : True := by sorry\n", encoding="utf-8")
            (head_worse / "A.lean").write_text(
                "theorem a : True := by sorry\ntheorem b : True := by sorry\n",
                encoding="utf-8",
            )
            (head_better / "A.lean").write_text("theorem a : True := by trivial\n", encoding="utf-8")

            code_fail, out_fail, _ = _run_cli(
                ["delta", str(base), str(head_worse), "--fail-on-increase", "--github-annotations"]
            )
            self.assertEqual(code_fail, 1)
            self.assertIn("::warning file=A.lean", out_fail)

            code_ok, out_ok, _ = _run_cli(
                ["delta", str(base), str(head_better), "--fail-on-increase", "--json"]
            )
            self.assertEqual(code_ok, 0)
            data = json.loads(out_ok)
            self.assertFalse(data["has_increase"])
            self.assertEqual(data["removed"]["sorry"], 1)

    def test_badge_shields_and_svg_colors(self) -> None:
        from lean_sorry_tracker.scanner import ScanResult

        clean = ScanResult(root=".", files=[scan_source("theorem a : True := by trivial\n", "A.lean")])
        yellow = ScanResult(root=".", files=[scan_source("theorem a : True := by sorry\n", "A.lean")])
        orange = ScanResult(
            root=".",
            files=[scan_source("\n".join("theorem t := by sorry" for _ in range(8)), "A.lean")],
        )
        red = ScanResult(
            root=".",
            files=[scan_source("\n".join("theorem t := by sorry" for _ in range(25)), "A.lean")],
        )

        self.assertEqual(render_badge_shields(clean)["color"], "brightgreen")
        self.assertEqual(render_badge_shields(yellow)["color"], "yellow")
        self.assertEqual(render_badge_shields(orange)["color"], "orange")
        self.assertEqual(render_badge_shields(red)["color"], "red")
        self.assertEqual(render_badge_shields(clean)["schemaVersion"], 1)

        svg = render_badge_svg(clean, label="lean <proofs>")
        root_elem = ET.fromstring(svg)
        self.assertTrue(root_elem.tag.endswith("svg"))
        self.assertIn("0 (100.0%)", svg)

    def test_badge_and_chart_cli_file_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
            (repo / "Lib.lean").write_text("theorem x : True := by sorry\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "c1"], check=True, capture_output=True, env=env)
            (repo / "Lib.lean").write_text("theorem x : True := by trivial\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "c2"], check=True, capture_output=True, env=env)

            shields_code, shields_out, _ = _run_cli(["badge", str(repo), "--format", "shields"])
            self.assertEqual(shields_code, 0)
            shields_json = json.loads(shields_out)
            self.assertEqual(shields_json["color"], "brightgreen")

            badge_path = repo / "out" / "badge.svg"
            b_code, _, _ = _run_cli(["badge", str(repo), "--format", "svg", "--out", str(badge_path)])
            self.assertEqual(b_code, 0)
            ET.fromstring(badge_path.read_text(encoding="utf-8"))

            chart_path = repo / "out" / "burndown.svg"
            c_code, _, _ = _run_cli(["chart", str(repo), "--out", str(chart_path)])
            self.assertEqual(c_code, 0)
            chart_svg = chart_path.read_text(encoding="utf-8")
            chart_elem = ET.fromstring(chart_svg)
            self.assertTrue(chart_elem.tag.endswith("svg"))
            self.assertIn("Total Issues", chart_svg)
            self.assertIn("Completion %", chart_svg)

    def test_cli_missing_path_returns_nonzero(self) -> None:
        code, _, err = _run_cli(["scan", "/nonexistent/lean/path/xyz"])
        self.assertEqual(code, 1)
        self.assertIn("error:", err)

    def test_action_yml_structure(self) -> None:
        action_file = Path(__file__).resolve().parents[1] / "action.yml"
        self.assertTrue(action_file.is_file())
        content = action_file.read_text(encoding="utf-8")
        self.assertIn('using: "composite"', content)
        self.assertIn("lean_sorry_tracker", content)
        self.assertIn("fail-on-increase:", content)
        self.assertIn("ignore-files:", content)
        self.assertIn("sorry-count:", content)
        self.assertIn("completion-pct:", content)

    def test_cli_help_all_subcommands(self) -> None:
        for argv in (
            ["--help"],
            ["scan", "--help"],
            ["history", "--help"],
            ["delta", "--help"],
            ["badge", "--help"],
            ["chart", "--help"],
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                with self.assertRaises(SystemExit) as ctx:
                    main(argv)
            self.assertEqual(ctx.exception.code, 0)
            self.assertIn("usage:", out.getvalue())

    def test_cli_history_formats_and_step_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
            (repo / "A.lean").write_text("theorem a : True := by sorry\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "c1"], check=True, capture_output=True, env=env)

            summary_file = repo / "summary.md"
            old_env = os.environ.get("GITHUB_STEP_SUMMARY")
            os.environ["GITHUB_STEP_SUMMARY"] = str(summary_file)
            try:
                c_tbl, out_tbl, _ = _run_cli(["history", str(repo), "--limit", "5", "--step-summary"])
                c_md, out_md, _ = _run_cli(["history", str(repo), "--format", "markdown"])
                c_js, out_js, _ = _run_cli(["history", str(repo), "--json"])
            finally:
                if old_env is None:
                    os.environ.pop("GITHUB_STEP_SUMMARY", None)
                else:
                    os.environ["GITHUB_STEP_SUMMARY"] = old_env

            self.assertEqual(c_tbl, 0)
            self.assertIn("Commit", out_tbl)
            self.assertEqual(c_md, 0)
            self.assertIn("### Lean Sorry History", out_md)
            self.assertEqual(c_js, 0)
            hist_data = json.loads(out_js)
            self.assertEqual(len(hist_data["entries"]), 1)
            self.assertIn("commit", hist_data["entries"][0])
            self.assertIn("### Lean Sorry History", summary_file.read_text(encoding="utf-8"))

    def test_cli_badge_from_json_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "A.lean").write_text("theorem a : True := by trivial\n", encoding="utf-8")
            _, json_out, _ = _run_cli(["scan", str(root), "--json"])
            report = root / "report.json"
            report.write_text(json_out, encoding="utf-8")

            code, out, _ = _run_cli(["badge", str(report), "--format", "shields", "--label", "proofs"])
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertEqual(payload["label"], "proofs")
            self.assertEqual(payload["color"], "brightgreen")

            svg_code, svg_out, _ = _run_cli(["badge", str(report), "--format", "svg"])
            self.assertEqual(svg_code, 0)
            ET.fromstring(svg_out)

    def test_chart_empty_repo_and_single_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
            code0, svg0, _ = _run_cli(["chart", str(repo)])
            self.assertEqual(code0, 0)
            ET.fromstring(svg0)
            self.assertIn("No git commits", svg0)

            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            (repo / "A.lean").write_text("theorem a : True := by sorry\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "c1"], check=True, capture_output=True, env=env)
            code1, svg1, _ = _run_cli(["chart", str(repo)])
            self.assertEqual(code1, 0)
            ET.fromstring(svg1)
            self.assertIn("100%", svg1)

    def test_delta_formats_markdown_and_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = Path(tmp) / "b"
            h = Path(tmp) / "h"
            b.mkdir()
            h.mkdir()
            (b / "A.lean").write_text("theorem a : True := by sorry\n", encoding="utf-8")
            (h / "A.lean").write_text("theorem a : True := by trivial\n", encoding="utf-8")

            c1, out1, _ = _run_cli(["delta", str(b), str(h), "--format", "table"])
            c2, out2, _ = _run_cli(["delta", str(b), str(h), "--format", "markdown"])
            self.assertEqual(c1, 0)
            self.assertIn("Delta:", out1)
            self.assertEqual(c2, 0)
            self.assertIn("### Lean Sorry Delta", out2)


if __name__ == "__main__":
    unittest.main()
