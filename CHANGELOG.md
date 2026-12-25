# Changelog

## 0.1.0

- Initial release of `lean-sorry-tracker`.
- Added comment/string-safe Lean 4 scanner counting `theorem`/`lemma`/`def`/`instance` declarations and `sorry`/`admit`/`native_decide`/`axiom` occurrences with exact line numbers and completion percentages.
- Added read-only git history burndown tracking (`history`) and snapshot/directory/JSON comparison (`delta --fail-on-increase`).
- Added Shields.io JSON and SVG badge generation (`badge`), self-contained SVG burndown charts (`chart`), table/Markdown/JSON output formats, GitHub annotations, and `$GITHUB_STEP_SUMMARY` integration.
- Added composite `action.yml` for GitHub Actions CI workflows.
