# lean-sorry-tracker

Zero-dependency Python 3.9+ CLI and GitHub Action to track `sorry`, `admit`, `native_decide`, and `axiom` occurrences and proof completion progress across Lean 4 projects.

## Features

- **Comment- & string-safe Lean 4 scanner**: Strips `--` comments, nested `/- ... -/` block comments, `r#"..."#` raw strings, `"..."` strings, character literals, and `«...»` quoted identifiers while preserving exact line and column numbers.
- **Declaration & marker tracking**: Counts `theorem`, `lemma`, `def`, and `instance` declarations alongside `sorry`, `admit`, `native_decide`, and `axiom` occurrences, computing per-file and total completion percentages.
- **Read-only git burndown history**: Inspects local git history without modifying the working tree.
- **Snapshot delta gating**: Compares directories, JSON reports, or git revisions with `--fail-on-increase`.
- **CI & visual reporting**: Table, Markdown, JSON, GitHub `::warning` annotations, `$GITHUB_STEP_SUMMARY`, Shields.io JSON/SVG badges, and self-contained SVG burndown charts.

## Quick Start

```bash
pip install .
lean-sorry-tracker --version
```

Or run directly from source without installing:

```bash
PYTHONPATH=src python3 -m lean_sorry_tracker scan .
```

## CLI Examples

```bash
# Scan a Lean 4 repository while ignoring challenge files
lean-sorry-tracker scan . --ignore-file Challenge.lean --format table

# Export a JSON snapshot and emit GitHub annotations
lean-sorry-tracker scan . --json > baseline.json
lean-sorry-tracker scan . --github-annotations --step-summary

# Compare two snapshots and fail CI if incomplete markers increased
lean-sorry-tracker delta baseline.json . --fail-on-increase

# Inspect git history burndown (last 15 commits)
lean-sorry-tracker history . --limit 15 --format markdown

# Generate Shields.io JSON, SVG badge, and SVG burndown chart
lean-sorry-tracker badge . --format shields
lean-sorry-tracker badge . --format svg --out badge.svg
lean-sorry-tracker chart . --limit 30 --out burndown.svg
```

## GitHub Action

```yaml
- uses: liuhua3251/lean-sorry-tracker@v0.1.0
  with:
    path: .
    ignore-files: Challenge.lean
    github-annotations: "true"
    step-summary: "true"
```

## License

Apache-2.0 — see [LICENSE](LICENSE).
