"""Command-line interface for lean-sorry-tracker."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import List, Optional, Sequence

from . import __version__
from .delta import compute_delta, load_snapshot
from .history import collect_history
from .render import (
    render_badge_shields,
    render_badge_svg,
    render_burndown_svg,
    render_delta,
    render_github_annotations_delta,
    render_github_annotations_scan,
    render_history,
    render_scan,
    write_step_summary,
)
from .scanner import ScanResult, scan_path


def _add_common_ignore(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--ignore-file",
        action="append",
        default=[],
        metavar="PATTERN",
        help="File name, relative path, or glob to skip (repeatable, e.g. --ignore-file Challenge.lean).",
    )


def _add_output_format(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        choices=("table", "markdown", "json"),
        default="table",
        help="Output format (default: table).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output (shorthand for --format json).",
    )


def _resolve_format(args: argparse.Namespace) -> str:
    if getattr(args, "json", False):
        return "json"
    return str(getattr(args, "format", "table"))


def _emit_annotations(lines: Sequence[str], fmt: str) -> None:
    if not lines:
        return
    stream = sys.stderr if fmt == "json" else sys.stdout
    for line in lines:
        print(line, file=stream)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lean-sorry-tracker",
        description="Track Lean 4 sorry, admit, native_decide, and axiom completion progress.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    # scan
    p_scan = subparsers.add_parser(
        "scan",
        help="Scan a Lean 4 file or directory for declarations and incomplete markers.",
    )
    p_scan.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Path to a Lean file or project directory (default: .).",
    )
    _add_common_ignore(p_scan)
    _add_output_format(p_scan)
    p_scan.add_argument(
        "--github-annotations",
        action="store_true",
        help="Emit GitHub Actions ::warning annotations for each occurrence.",
    )
    p_scan.add_argument(
        "--step-summary",
        action="store_true",
        help="Append Markdown summary to $GITHUB_STEP_SUMMARY when set.",
    )

    # history
    p_hist = subparsers.add_parser(
        "history",
        help="Build a burndown series from local git commit history (read-only).",
    )
    p_hist.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Path inside a git repository (default: .).",
    )
    p_hist.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of recent commits to analyze (default: 20).",
    )
    _add_common_ignore(p_hist)
    _add_output_format(p_hist)
    p_hist.add_argument(
        "--step-summary",
        action="store_true",
        help="Append Markdown summary to $GITHUB_STEP_SUMMARY when set.",
    )

    # delta
    p_delta = subparsers.add_parser(
        "delta",
        help="Compare two snapshots (directories, JSON scan reports, or git revisions).",
    )
    p_delta.add_argument("base", help="Baseline directory, JSON report, or git revision.")
    p_delta.add_argument("head", help="Target directory, JSON report, or git revision.")
    _add_common_ignore(p_delta)
    _add_output_format(p_delta)
    p_delta.add_argument(
        "--fail-on-increase",
        action="store_true",
        help="Exit with status 1 if total incomplete markers increased.",
    )
    p_delta.add_argument(
        "--github-annotations",
        action="store_true",
        help="Emit GitHub Actions ::warning annotations for regressions.",
    )
    p_delta.add_argument(
        "--step-summary",
        action="store_true",
        help="Append Markdown summary to $GITHUB_STEP_SUMMARY when set.",
    )

    # badge
    p_badge = subparsers.add_parser(
        "badge",
        help="Generate a Shields.io JSON payload or SVG badge from a project or scan JSON.",
    )
    p_badge.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Project directory, .lean file, or scan JSON report (default: .).",
    )
    _add_common_ignore(p_badge)
    p_badge.add_argument(
        "--format",
        choices=("shields", "svg"),
        default="shields",
        help="Badge output format: shields (JSON) or svg (default: shields).",
    )
    p_badge.add_argument(
        "--label",
        default="sorry",
        help="Left-side badge label text (default: sorry).",
    )
    p_badge.add_argument(
        "--out",
        default=None,
        help="Optional file path to write the badge instead of stdout.",
    )

    # chart
    p_chart = subparsers.add_parser(
        "chart",
        help="Render a self-contained SVG burndown chart from git history.",
    )
    p_chart.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Path inside a git repository (default: .).",
    )
    p_chart.add_argument(
        "--limit",
        type=int,
        default=30,
        help="Maximum number of commits to include (default: 30).",
    )
    _add_common_ignore(p_chart)
    p_chart.add_argument(
        "--title",
        default="Lean Sorry Burndown",
        help="Chart title text.",
    )
    p_chart.add_argument(
        "--out",
        default=None,
        help="Output SVG path (writes to stdout if omitted or '-').",
    )

    return parser


def _cmd_scan(args: argparse.Namespace) -> int:
    fmt = _resolve_format(args)
    result = scan_path(args.path, ignore_files=args.ignore_file)
    print(render_scan(result, fmt=fmt))
    if args.github_annotations:
        _emit_annotations(render_github_annotations_scan(result), fmt)
    if args.step_summary:
        write_step_summary(render_scan(result, fmt="markdown"))
    return 0


def _cmd_history(args: argparse.Namespace) -> int:
    fmt = _resolve_format(args)
    result = collect_history(
        args.path,
        limit=args.limit,
        ignore_files=args.ignore_file,
    )
    print(render_history(result, fmt=fmt))
    if args.step_summary:
        write_step_summary(render_history(result, fmt="markdown"))
    return 0


def _cmd_delta(args: argparse.Namespace) -> int:
    fmt = _resolve_format(args)
    base_scan = load_snapshot(args.base, ignore_files=args.ignore_file)
    head_scan = load_snapshot(args.head, ignore_files=args.ignore_file)
    delta = compute_delta(
        base_scan,
        head_scan,
        base_label=str(args.base),
        head_label=str(args.head),
    )
    print(render_delta(delta, fmt=fmt))
    if args.github_annotations:
        _emit_annotations(render_github_annotations_delta(delta), fmt)
    if args.step_summary:
        write_step_summary(render_delta(delta, fmt="markdown"))
    if args.fail_on_increase and delta.has_increase:
        return 1
    return 0


def _cmd_badge(args: argparse.Namespace) -> int:
    target = Path(args.path)
    if target.is_file() and target.suffix.lower() == ".json":
        raw = json.loads(target.read_text(encoding="utf-8"))
        scan_res = ScanResult.from_dict(raw)
    else:
        scan_res = scan_path(target, ignore_files=args.ignore_file)

    if args.format == "shields":
        output = json.dumps(render_badge_shields(scan_res, label=args.label), indent=2)
    else:
        output = render_badge_svg(scan_res, label=args.label)

    if args.out and args.out != "-":
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output if output.endswith("\n") else output + "\n", encoding="utf-8")
    else:
        print(output, end="" if output.endswith("\n") else "\n")
    return 0


def _cmd_chart(args: argparse.Namespace) -> int:
    history = collect_history(
        args.path,
        limit=args.limit,
        ignore_files=args.ignore_file,
    )
    svg = render_burndown_svg(history, title=args.title)
    if args.out and args.out != "-":
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(svg, encoding="utf-8")
    else:
        print(svg, end="" if svg.endswith("\n") else "\n")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    handlers = {
        "scan": _cmd_scan,
        "history": _cmd_history,
        "delta": _cmd_delta,
        "badge": _cmd_badge,
        "chart": _cmd_chart,
    }
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
