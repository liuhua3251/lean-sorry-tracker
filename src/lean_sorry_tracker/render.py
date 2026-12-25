"""Output formatters, GitHub CI helpers, SVG badges, and SVG burndown charts."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple
from xml.sax.saxutils import escape

from .delta import DeltaResult
from .history import HistoryResult
from .scanner import ScanResult

_COLOR_HEX = {
    "brightgreen": "#4c1",
    "green": "#97ca00",
    "yellow": "#dfb317",
    "orange": "#fe7d37",
    "red": "#e05d44",
    "lightgrey": "#9f9f9f",
}


def _signed(val: int) -> str:
    if val > 0:
        return f"+{val}"
    return str(val)


def _signed_float(val: float) -> str:
    if val > 0:
        return f"+{val:.2f}%"
    return f"{val:.2f}%"


def _format_table(headers: Sequence[str], rows: Sequence[Sequence[str]], alignments: Sequence[str] = ()) -> str:
    """Render a clean plain-text ASCII table (non-TTY safe, zero ANSI codes)."""
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            if idx < len(widths):
                widths[idx] = max(widths[idx], len(cell))

    def _pad(text: str, width: int, align: str) -> str:
        if align == "r":
            return text.rjust(width)
        return text.ljust(width)

    aligns = [
        alignments[i] if i < len(alignments) else "l"
        for i in range(len(headers))
    ]
    header_line = " | ".join(_pad(h, widths[i], aligns[i]) for i, h in enumerate(headers))
    sep_line = "-+-".join("-" * widths[i] for i in range(len(headers)))
    body_lines = [
        " | ".join(_pad(row[i], widths[i], aligns[i]) for i in range(len(headers)))
        for row in rows
    ]
    return "\n".join([header_line, sep_line, *body_lines])


def _format_markdown_table(headers: Sequence[str], rows: Sequence[Sequence[str]], alignments: Sequence[str] = ()) -> str:
    aligns = [
        alignments[i] if i < len(alignments) else "l"
        for i in range(len(headers))
    ]
    header_line = "| " + " | ".join(headers) + " |"
    sep_cells = ["---:" if a == "r" else ":---" for a in aligns]
    sep_line = "| " + " | ".join(sep_cells) + " |"
    body_lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([header_line, sep_line, *body_lines])


def render_scan(result: ScanResult, fmt: str = "table") -> str:
    """Render a ScanResult in table, markdown, or json format."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)

    headers = ["File", "Decls", "sorry", "admit", "native_decide", "axiom", "Issues", "Completion"]
    aligns = ["l", "r", "r", "r", "r", "r", "r", "r"]
    rows: List[List[str]] = [
        [
            f.path,
            str(f.declarations),
            str(f.sorry_count),
            str(f.admit_count),
            str(f.native_decide_count),
            str(f.axiom_count),
            str(f.issue_count),
            f"{f.completion_pct:.1f}%",
        ]
        for f in result.files
    ]
    rows.append(
        [
            "TOTAL",
            str(result.declarations),
            str(result.sorry_count),
            str(result.admit_count),
            str(result.native_decide_count),
            str(result.axiom_count),
            str(result.issue_count),
            f"{result.completion_pct:.1f}%",
        ]
    )

    if fmt == "markdown":
        lines = [
            "### Lean Sorry Tracker Scan",
            "",
            f"- **Root**: `{result.root}`",
            f"- **Files scanned**: {result.files_scanned}",
            f"- **Declarations**: {result.declarations}",
            f"- **Remaining issues**: {result.issue_count} "
            f"(sorry: {result.sorry_count}, admit: {result.admit_count}, "
            f"native_decide: {result.native_decide_count}, axiom: {result.axiom_count})",
            f"- **Completion**: {result.completion_pct:.2f}%",
            "",
            _format_markdown_table(headers, rows, aligns),
        ]
        return "\n".join(lines)

    if fmt == "table":
        if not result.files:
            return f"No .lean files found under {result.root} (completion: 100.0%)."
        table = _format_table(headers, rows, aligns)
        summary = (
            f"Scan root: {result.root} | Files: {result.files_scanned} | "
            f"Declarations: {result.declarations} | Issues: {result.issue_count} | "
            f"Completion: {result.completion_pct:.2f}%"
        )
        return f"{table}\n\n{summary}"

    raise ValueError(f"Unsupported format: {fmt}")


def render_history(result: HistoryResult, fmt: str = "table") -> str:
    """Render a HistoryResult in table, markdown, or json format."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)

    headers = ["Commit", "Date", "Files", "Decls", "sorry", "admit", "axiom", "Issues", "Completion"]
    aligns = ["l", "l", "r", "r", "r", "r", "r", "r", "r"]
    rows: List[List[str]] = [
        [
            e.commit,
            e.date[:10] if len(e.date) >= 10 else e.date,
            str(e.files_scanned),
            str(e.declarations),
            str(e.sorry_count),
            str(e.admit_count),
            str(e.axiom_count),
            str(e.issue_count),
            f"{e.completion_pct:.1f}%",
        ]
        for e in result.entries
    ]

    if fmt == "markdown":
        if not rows:
            return "### Lean Sorry History\n\nNo git commits found."
        lines = [
            "### Lean Sorry History",
            "",
            f"- **Repository**: `{result.repo_root}`",
            f"- **Commits analyzed**: {len(result.entries)} (oldest to newest)",
            "",
            _format_markdown_table(headers, rows, aligns),
        ]
        return "\n".join(lines)

    if fmt == "table":
        if not rows:
            return f"No git commits found in {result.repo_root}."
        return _format_table(headers, rows, aligns)

    raise ValueError(f"Unsupported format: {fmt}")


def render_delta(result: DeltaResult, fmt: str = "table") -> str:
    """Render a DeltaResult in table, markdown, or json format."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)

    summary_headers = ["Metric", "Base", "Head", "Delta"]
    summary_aligns = ["l", "r", "r", "r"]
    summary_rows = [
        ["Declarations", str(result.base.declarations), str(result.head.declarations), _signed(result.declarations_delta)],
        ["sorry", str(result.base.sorry_count), str(result.head.sorry_count), _signed(result.sorry_delta)],
        ["admit", str(result.base.admit_count), str(result.head.admit_count), _signed(result.admit_delta)],
        ["native_decide", str(result.base.native_decide_count), str(result.head.native_decide_count), _signed(result.native_decide_delta)],
        ["axiom", str(result.base.axiom_count), str(result.head.axiom_count), _signed(result.axiom_delta)],
        ["Total issues", str(result.base.issue_count), str(result.head.issue_count), _signed(result.issue_delta)],
        ["Completion", f"{result.base.completion_pct:.2f}%", f"{result.head.completion_pct:.2f}%", _signed_float(result.completion_pct_delta)],
    ]

    file_headers = ["File", "Status", "Base Issues", "Head Issues", "Delta", "Completion"]
    file_aligns = ["l", "l", "r", "r", "r", "r"]
    file_rows = [
        [
            d.path,
            d.status,
            str(d.base_issues),
            str(d.head_issues),
            _signed(d.issue_delta),
            f"{d.head_completion_pct:.1f}%",
        ]
        for d in result.file_diffs
    ]

    added = result.added
    removed = result.removed

    if fmt == "markdown":
        lines = [
            "### Lean Sorry Delta",
            "",
            f"- **Base**: `{result.base_label}`",
            f"- **Head**: `{result.head_label}`",
            f"- **Added**: {added['total']} (sorry: {added['sorry']}, admit: {added['admit']}, native_decide: {added['native_decide']}, axiom: {added['axiom']})",
            f"- **Removed**: {removed['total']} (sorry: {removed['sorry']}, admit: {removed['admit']}, native_decide: {removed['native_decide']}, axiom: {removed['axiom']})",
            "",
            _format_markdown_table(summary_headers, summary_rows, summary_aligns),
        ]
        if file_rows:
            lines.extend(["", "#### Changed Files", "", _format_markdown_table(file_headers, file_rows, file_aligns)])
        else:
            lines.extend(["", f"No per-file metric changes ({result.unchanged_files} unchanged files)."])
        return "\n".join(lines)

    if fmt == "table":
        parts = [
            f"Delta: {result.base_label} -> {result.head_label}",
            _format_table(summary_headers, summary_rows, summary_aligns),
            f"Added issues: {added['total']} | Removed issues: {removed['total']} | Unchanged files: {result.unchanged_files}",
        ]
        if file_rows:
            parts.append("")
            parts.append(_format_table(file_headers, file_rows, file_aligns))
        return "\n".join(parts)

    raise ValueError(f"Unsupported format: {fmt}")


def render_github_annotations_scan(result: ScanResult) -> List[str]:
    """Build GitHub Actions `::warning` workflow commands for every occurrence."""
    lines: List[str] = []
    for file_res in result.files:
        for occ in file_res.occurrences:
            lines.append(
                f"::warning file={file_res.path},line={occ.line},col={occ.column}::"
                f"Lean incomplete marker `{occ.kind}` at {file_res.path}:{occ.line}:{occ.column}"
            )
    return lines


def render_github_annotations_delta(result: DeltaResult) -> List[str]:
    """Build GitHub Actions `::warning` lines for files with increased issues."""
    lines: List[str] = []
    for diff in result.file_diffs:
        if diff.issue_delta <= 0:
            continue
        if diff.head_occurrences:
            for occ in diff.head_occurrences:
                lines.append(
                    f"::warning file={diff.path},line={occ.line},col={occ.column}::"
                    f"Issues increased (+{diff.issue_delta}) in {diff.path}: `{occ.kind}` at line {occ.line}"
                )
        else:
            lines.append(
                f"::warning file={diff.path}::"
                f"Issues increased (+{diff.issue_delta}) in {diff.path}"
            )
    return lines


def write_step_summary(markdown_text: str) -> bool:
    """Append markdown content to $GITHUB_STEP_SUMMARY if configured."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return False
    target = Path(summary_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(markdown_text.rstrip() + "\n\n")
    return True


def _badge_color_name(issue_count: int) -> str:
    if issue_count <= 0:
        return "brightgreen"
    if issue_count <= 5:
        return "yellow"
    if issue_count <= 20:
        return "orange"
    return "red"


def render_badge_shields(result: ScanResult, label: str = "sorry") -> Dict[str, Any]:
    """Return a Shields.io endpoint JSON payload."""
    issues = result.issue_count
    message = f"{issues} ({result.completion_pct:.1f}%)"
    return {
        "schemaVersion": 1,
        "label": label,
        "message": message,
        "color": _badge_color_name(issues),
    }


def _approx_text_width(text: str) -> int:
    return max(24, len(text) * 7 + 12)


def render_badge_svg(result: ScanResult, label: str = "sorry") -> str:
    """Render a self-contained Shields-style flat SVG badge."""
    payload = render_badge_shields(result, label=label)
    lbl = str(payload["label"])
    msg = str(payload["message"])
    color_hex = _COLOR_HEX.get(str(payload["color"]), "#9f9f9f")

    lw = _approx_text_width(lbl)
    rw = _approx_text_width(msg)
    total_w = lw + rw
    height = 20

    lbl_x = lw / 2
    msg_x = lw + rw / 2
    escaped_lbl = escape(lbl)
    escaped_msg = escape(msg)
    aria = escape(f"{lbl}: {msg}")

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{height}" '
        f'role="img" aria-label="{aria}">\n'
        f"  <title>{aria}</title>\n"
        f'  <linearGradient id="s" x2="0" y2="100%">\n'
        f'    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>\n'
        f'    <stop offset="1" stop-opacity=".1"/>\n'
        f"  </linearGradient>\n"
        f'  <clipPath id="r">\n'
        f'    <rect width="{total_w}" height="{height}" rx="3" fill="#fff"/>\n'
        f"  </clipPath>\n"
        f'  <g clip-path="url(#r)">\n'
        f'    <rect width="{lw}" height="{height}" fill="#555"/>\n'
        f'    <rect x="{lw}" width="{rw}" height="{height}" fill="{color_hex}"/>\n'
        f'    <rect width="{total_w}" height="{height}" fill="url(#s)"/>\n'
        f"  </g>\n"
        f'  <g fill="#fff" text-anchor="middle" '
        f'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" '
        f'text-rendering="geometricPrecision" font-size="11">\n'
        f'    <text x="{lbl_x:.1f}" y="14">{escaped_lbl}</text>\n'
        f'    <text x="{msg_x:.1f}" y="14">{escaped_msg}</text>\n'
        f"  </g>\n"
        f"</svg>\n"
    )


def render_burndown_svg(
    history: HistoryResult,
    title: str = "Lean Sorry Burndown",
) -> str:
    """Render a clean, self-contained SVG burndown chart from HistoryResult."""
    width = 800
    height = 420
    pad_left = 68
    pad_right = 68
    pad_top = 74
    pad_bottom = 70
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom
    safe_title = escape(title)

    entries = history.entries
    if not entries:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}" role="img" aria-label="{safe_title}">\n'
            f"  <title>{safe_title}</title>\n"
            f'  <rect width="{width}" height="{height}" rx="10" fill="#ffffff" stroke="#e2e8f0"/>\n'
            f'  <text x="32" y="40" font-family="system-ui,-apple-system,sans-serif" '
            f'font-size="18" font-weight="700" fill="#0f172a">{safe_title}</text>\n'
            f'  <text x="{width / 2:.1f}" y="{height / 2:.1f}" text-anchor="middle" '
            f'font-family="system-ui,-apple-system,sans-serif" font-size="14" fill="#64748b">'
            f"No git commits with Lean history found.</text>\n"
            f"</svg>\n"
        )

    max_issues = max(max(e.issue_count for e in entries), 4)
    # Round y_max up to a nice multiple of 4 for clean gridlines
    y_max = ((max_issues + 3) // 4) * 4

    n = len(entries)
    if n == 1:
        xs = [pad_left + plot_w / 2.0]
    else:
        xs = [pad_left + (i * plot_w) / (n - 1) for i in range(n)]

    def _y_issue(val: int) -> float:
        return pad_top + plot_h - (val / y_max) * plot_h

    def _y_pct(pct: float) -> float:
        clamped = max(0.0, min(100.0, pct))
        return pad_top + plot_h - (clamped / 100.0) * plot_h

    issue_pts: List[Tuple[float, float]] = [
        (xs[i], _y_issue(e.issue_count)) for i, e in enumerate(entries)
    ]
    pct_pts: List[Tuple[float, float]] = [
        (xs[i], _y_pct(e.completion_pct)) for i, e in enumerate(entries)
    ]

    latest = entries[-1]
    subtitle = escape(
        f"Latest {latest.commit}: {latest.issue_count} issues "
        f"(sorry {latest.sorry_count}, admit {latest.admit_count}, axiom {latest.axiom_count}) "
        f"· {latest.completion_pct:.1f}% complete"
    )

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{safe_title}">',
        f"  <title>{safe_title}</title>",
        "  <defs>",
        '    <linearGradient id="issueArea" x1="0" y1="0" x2="0" y2="1">',
        '      <stop offset="0%" stop-color="#ef4444" stop-opacity="0.22"/>',
        '      <stop offset="100%" stop-color="#ef4444" stop-opacity="0.02"/>',
        "    </linearGradient>",
        "  </defs>",
        f'  <rect width="{width}" height="{height}" rx="10" fill="#ffffff" stroke="#e2e8f0"/>',
        '  <g font-family="system-ui,-apple-system,Segoe UI,sans-serif">',
        f'    <text x="32" y="36" font-size="18" font-weight="700" fill="#0f172a">{safe_title}</text>',
        f'    <text x="32" y="56" font-size="12" fill="#475569">{subtitle}</text>',
        "  </g>",
    ]

    # Gridlines & Y-axis ticks (5 steps: 0, 25%, 50%, 75%, 100%)
    parts.append('  <g font-family="system-ui,-apple-system,sans-serif" font-size="11" fill="#64748b">')
    for step in range(5):
        frac = step / 4.0
        y_pos = pad_top + plot_h - frac * plot_h
        issue_tick = int(round(frac * y_max))
        pct_tick = int(round(frac * 100))
        parts.append(
            f'    <line x1="{pad_left}" y1="{y_pos:.1f}" x2="{pad_left + plot_w}" '
            f'y2="{y_pos:.1f}" stroke="#e2e8f0" stroke-dasharray="3,3"/>'
        )
        parts.append(
            f'    <text x="{pad_left - 10}" y="{y_pos + 4:.1f}" text-anchor="end">{issue_tick}</text>'
        )
        parts.append(
            f'    <text x="{pad_left + plot_w + 10}" y="{y_pos + 4:.1f}" text-anchor="start">{pct_tick}%</text>'
        )
    parts.append("  </g>")

    # Axes
    parts.append(
        f'  <line x1="{pad_left}" y1="{pad_top + plot_h}" '
        f'x2="{pad_left + plot_w}" y2="{pad_top + plot_h}" stroke="#94a3b8" stroke-width="1.2"/>'
    )
    parts.append(
        f'  <line x1="{pad_left}" y1="{pad_top}" '
        f'x2="{pad_left}" y2="{pad_top + plot_h}" stroke="#94a3b8" stroke-width="1.2"/>'
    )
    parts.append(
        f'  <line x1="{pad_left + plot_w}" y1="{pad_top}" '
        f'x2="{pad_left + plot_w}" y2="{pad_top + plot_h}" stroke="#94a3b8" stroke-width="1.2"/>'
    )

    # Issue area + line
    if n >= 2:
        area_coords = (
            f"{issue_pts[0][0]:.1f},{pad_top + plot_h:.1f} "
            + " ".join(f"{x:.1f},{y:.1f}" for x, y in issue_pts)
            + f" {issue_pts[-1][0]:.1f},{pad_top + plot_h:.1f}"
        )
        parts.append(f'  <polygon points="{area_coords}" fill="url(#issueArea)"/>')
        issue_line = " ".join(f"{x:.1f},{y:.1f}" for x, y in issue_pts)
        parts.append(
            f'  <polyline points="{issue_line}" fill="none" stroke="#dc2626" '
            f'stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
        )
        pct_line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pct_pts)
        parts.append(
            f'  <polyline points="{pct_line}" fill="none" stroke="#059669" '
            f'stroke-width="2" stroke-dasharray="5,4" stroke-linejoin="round" stroke-linecap="round"/>'
        )

    # Data points with hover titles
    for i, entry in enumerate(entries):
        ix, iy = issue_pts[i]
        px, py = pct_pts[i]
        tip = escape(
            f"{entry.commit} ({entry.date[:10]}): {entry.issue_count} issues, "
            f"{entry.completion_pct:.1f}% complete"
        )
        parts.append(
            f'  <circle cx="{ix:.1f}" cy="{iy:.1f}" r="3.6" fill="#dc2626" stroke="#fff" stroke-width="1.2">'
            f"<title>{tip}</title></circle>"
        )
        parts.append(
            f'  <circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="#059669" stroke="#fff" stroke-width="1.2">'
            f"<title>{tip}</title></circle>"
        )

    # X-axis tick labels (up to 6 evenly spaced labels)
    max_labels = min(n, 6)
    if max_labels == 1:
        label_indices = [0]
    else:
        label_indices = sorted({round(k * (n - 1) / (max_labels - 1)) for k in range(max_labels)})

    parts.append('  <g font-family="system-ui,-apple-system,sans-serif" font-size="10" fill="#64748b" text-anchor="middle">')
    for idx in label_indices:
        e = entries[idx]
        x_pos = xs[idx]
        short_date = e.date[:10] if len(e.date) >= 10 else e.date
        parts.append(f'    <text x="{x_pos:.1f}" y="{pad_top + plot_h + 18}">{escape(e.commit)}</text>')
        if short_date:
            parts.append(f'    <text x="{x_pos:.1f}" y="{pad_top + plot_h + 31}" fill="#94a3b8">{escape(short_date)}</text>')
    parts.append("  </g>")

    # Axis titles & Legend
    parts.append(
        f'  <g font-family="system-ui,-apple-system,sans-serif" font-size="11" fill="#475569">\n'
        f'    <text x="{pad_left}" y="{pad_top - 10}" font-weight="600" fill="#dc2626">Issues</text>\n'
        f'    <text x="{pad_left + plot_w}" y="{pad_top - 10}" text-anchor="end" font-weight="600" fill="#059669">Completion %</text>\n'
        f'    <line x1="{width - 255}" y1="32" x2="{width - 235}" y2="32" stroke="#dc2626" stroke-width="2.4"/>\n'
        f'    <text x="{width - 230}" y="36">Total Issues</text>\n'
        f'    <line x1="{width - 140}" y1="32" x2="{width - 120}" y2="32" stroke="#059669" stroke-width="2" stroke-dasharray="5,4"/>\n'
        f'    <text x="{width - 115}" y="36">Completion %</text>\n'
        f"  </g>"
    )
    parts.append("</svg>\n")
    return "\n".join(parts)
