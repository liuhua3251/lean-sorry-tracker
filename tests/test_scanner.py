"""Unit tests for lean_sorry_tracker.scanner."""

from __future__ import annotations

import tempfile
from pathlib import Path
import unittest

from lean_sorry_tracker.scanner import scan_path, scan_source, strip_comments_and_strings


class ScannerTests(unittest.TestCase):
    def test_line_and_nested_block_comments_ignored(self) -> None:
        src = (
            "-- theorem fake : True := by sorry\n"
            "/- outer sorry\n"
            "   /- nested admit axiom native_decide -/\n"
            "   still inside comment: theorem t := sorry\n"
            "-/\n"
            "/-- doc comment with sorry and admit -/\n"
            "theorem real_ok : True := by trivial\n"
        )
        res = scan_source(src, path="Comments.lean")
        self.assertEqual(res.declarations, 1)
        self.assertEqual(res.declaration_breakdown["theorem"], 1)
        self.assertEqual(res.sorry_count, 0)
        self.assertEqual(res.admit_count, 0)
        self.assertEqual(res.axiom_count, 0)
        self.assertEqual(res.native_decide_count, 0)
        self.assertEqual(res.completion_pct, 100.0)

    def test_strings_raw_strings_and_char_literals_ignored(self) -> None:
        src = (
            'def s1 : String := "sorry admit native_decide axiom theorem"\n'
            'def s2 : String := "escaped \\"sorry\\" end"\n'
            'def s3 : String := r#"raw sorry\nmultiline admit"#\n'
            'def s4 : String := r##"nested "# sorry"##\n'
            "def c1 : Char := '\"'\n"
            "def c2 : Char := '\\''\n"
            "theorem real_sorry : False := by\n"
            "  sorry\n"
        )
        res = scan_source(src, path="Strings.lean")
        self.assertEqual(res.declarations, 7)
        self.assertEqual(res.declaration_breakdown["def"], 6)
        self.assertEqual(res.declaration_breakdown["theorem"], 1)
        self.assertEqual(res.sorry_count, 1)
        self.assertEqual(res.admit_count, 0)
        self.assertEqual(res.occurrences[0].kind, "sorry")
        self.assertEqual(res.occurrences[0].line, 9)
        self.assertEqual(res.occurrences[0].column, 3)

    def test_guillemet_and_identifier_boundaries(self) -> None:
        src = (
            "def «sorry» := 1\n"
            "def sorry_helper := 2\n"
            "def my_sorry' := 3\n"
            "def x := Foo.sorry\n"
            "def y := obj.def\n"
            "lemma real_lemma : True := by admit\n"
            "instance instTrue : Inhabited Unit := ⟨()⟩\n"
        )
        res = scan_source(src, path="Boundaries.lean")
        self.assertEqual(res.declarations, 7)
        self.assertEqual(res.declaration_breakdown["def"], 5)
        self.assertEqual(res.declaration_breakdown["lemma"], 1)
        self.assertEqual(res.declaration_breakdown["instance"], 1)
        self.assertEqual(res.sorry_count, 0)
        self.assertEqual(res.admit_count, 1)
        self.assertEqual(res.occurrences[0].line, 6)

    def test_exact_line_and_column_preservation(self) -> None:
        src = (
            "/- multi\n"
            "   line\n"
            "   comment -/\n"
            "axiom bad_ax : False\n"
            "theorem t1 : True := by\n"
            "  native_decide\n"
            "theorem t2 : False := by admit\n"
        )
        cleaned = strip_comments_and_strings(src)
        self.assertEqual(cleaned.count("\n"), src.count("\n"))

        res = scan_source(src, path="Lines.lean")
        self.assertEqual(res.axiom_count, 1)
        self.assertEqual(res.native_decide_count, 1)
        self.assertEqual(res.admit_count, 1)
        self.assertEqual(
            [(o.kind, o.line, o.column) for o in res.occurrences],
            [("axiom", 4, 1), ("native_decide", 6, 3), ("admit", 7, 26)],
        )

    def test_completion_percentage_edge_cases(self) -> None:
        # 0 decls, 0 issues -> 100.0%
        self.assertEqual(scan_source("import Mathlib\n").completion_pct, 100.0)
        # 0 decls, 1 issue -> 0.0%
        self.assertEqual(scan_source("axiom a : Prop\n").completion_pct, 0.0)
        # 4 decls, 1 issue -> 75.0%
        four = (
            "theorem a : True := by trivial\n"
            "theorem b : True := by trivial\n"
            "lemma c : True := by trivial\n"
            "def d : Nat := sorry\n"
        )
        self.assertEqual(scan_source(four).completion_pct, 75.0)
        # More issues than declarations -> clamped at 0.0%
        over = "theorem a : True := by sorry; sorry\n"
        self.assertEqual(scan_source(over).completion_pct, 0.0)

    def test_skip_dirs_and_repeatable_ignore_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / ".git" / "Ignored.lean").write_text("theorem x := sorry\n", encoding="utf-8")
            (root / ".lake" / "packages").mkdir(parents=True)
            (root / ".lake" / "packages" / "Dep.lean").write_text("theorem x := sorry\n", encoding="utf-8")
            (root / "build").mkdir()
            (root / "build" / "Gen.lean").write_text("theorem x := sorry\n", encoding="utf-8")
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "Cache.lean").write_text("theorem x := sorry\n", encoding="utf-8")

            (root / "src").mkdir()
            (root / "src" / "Main.lean").write_text(
                "theorem ok1 : True := by trivial\ntheorem ok2 : True := by trivial\n",
                encoding="utf-8",
            )
            (root / "src" / "Challenge.lean").write_text(
                "theorem hard : False := by sorry\n",
                encoding="utf-8",
            )
            (root / "src" / "Scratch.lean").write_text(
                "theorem wip : False := by admit\n",
                encoding="utf-8",
            )

            full = scan_path(root)
            self.assertEqual(full.files_scanned, 3)
            self.assertEqual(full.sorry_count, 1)
            self.assertEqual(full.admit_count, 1)

            filtered = scan_path(root, ignore_files=["Challenge.lean", "src/Scratch.lean"])
            self.assertEqual(filtered.files_scanned, 1)
            self.assertEqual(filtered.files[0].path, "src/Main.lean")
            self.assertEqual(filtered.issue_count, 0)
            self.assertEqual(filtered.completion_pct, 100.0)

    def test_weighted_total_completion_across_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "A.lean").write_text(
                "\n".join(f"theorem a{i} : True := by trivial" for i in range(9)) + "\n",
                encoding="utf-8",
            )
            (root / "B.lean").write_text("theorem b0 : False := by sorry\n", encoding="utf-8")
            res = scan_path(root)
            self.assertEqual(res.declarations, 10)
            self.assertEqual(res.issue_count, 1)
            self.assertEqual(res.completion_pct, 90.0)

    def test_single_file_scan_and_ignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "Single.lean"
            f.write_text("theorem x : True := by sorry\n", encoding="utf-8")
            res = scan_path(f)
            self.assertEqual(res.files_scanned, 1)
            self.assertEqual(res.sorry_count, 1)

            ignored = scan_path(f, ignore_files=["Single.lean"])
            self.assertEqual(ignored.files_scanned, 0)
            self.assertEqual(ignored.completion_pct, 100.0)

    def test_raw_string_multiple_hashes_and_unterminated(self) -> None:
        src = (
            'def raw := r###"contains "## and sorry and admit"###\n'
            "/- unterminated comment sorry\n"
        )
        res = scan_source(src, path="Raw.lean")
        self.assertEqual(res.declarations, 1)
        self.assertEqual(res.issue_count, 0)

    def test_unicode_identifiers_and_field_access(self) -> None:
        src = (
            "def sorry₁ := 1\n"
            "def x := Foo.axiom\n"
            "def y := bar.native_decide\n"
            "theorem thm₁ : True := by trivial\n"
        )
        res = scan_source(src, path="Unicode.lean")
        self.assertEqual(res.declarations, 4)
        self.assertEqual(res.issue_count, 0)

    def test_empty_directory_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = scan_path(tmp)
            self.assertEqual(res.files_scanned, 0)
            self.assertEqual(res.declarations, 0)
            self.assertEqual(res.issue_count, 0)
            self.assertEqual(res.completion_pct, 100.0)


if __name__ == "__main__":
    unittest.main()
