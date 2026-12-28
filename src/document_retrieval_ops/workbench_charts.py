"""Live chart boards for the Shiny search workbench."""

from __future__ import annotations

import math
from html import escape

HIT_COLOR = "#2c6a52"
TRACK = "#e3d6ba"
GRID = "#d9ccb0"
ACCENT = "#1f4d3a"
ACCENT_ALT = "#923a28"
TEXT = "#1f241d"
MUTED = "#6c6453"

CONFIDENCE_EDGES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
CONFIDENCE_LABELS = ("0-.2", ".2-.4", ".4-.6", ".6-.8", ".8-1")


def _to_float(value: object) -> float:
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return 0.0


def summarize_rows(
    rows: list[dict[str, str]],
    top_k: int,
    record_type: str | None = "all",
    min_confidence: float | None = 0.0,
) -> dict[str, object]:
    scores = [_to_float(row.get("score")) for row in rows]
    confidences = [_to_float(row.get("confidence")) for row in rows]
    requested = max(int(top_k), 0)
    returned = len(rows)
    mean_confidence = sum(confidences) / returned if returned else 0.0
    return {
        "returned": returned,
        "requested": requested,
        "open_slots": max(requested - returned, 0),
        "hit_rate": round(returned / requested, 3) if requested else 0.0,
        "mean_confidence": round(mean_confidence, 3),
        "top_score": round(max(scores), 2) if scores else 0.0,
        "record_type": record_type if record_type else "all",
        "min_confidence": round(float(min_confidence or 0.0), 2),
    }


def confidence_buckets(rows: list[dict[str, str]]) -> list[tuple[str, int]]:
    counts = [0] * (len(CONFIDENCE_LABELS))
    for row in rows:
        value = min(max(_to_float(row.get("confidence")), 0.0), 1.0)
        index = min(int(value * len(counts) + 1e-9), len(counts) - 1)
        counts[index] += 1
    return list(zip(CONFIDENCE_LABELS, counts, strict=True))


def type_breakdown(
    rows: list[dict[str, str]],
    catalog: dict[str, dict[str, str]] | None = None,
) -> list[tuple[str, int]]:
    meta = catalog or {}
    counts: dict[str, int] = {}
    for row in rows:
        doc_id = row.get("doc_id", "")
        kind = meta.get(doc_id, {}).get("record_type") or "unknown"
        counts[kind] = counts.get(kind, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def _donut_svg(returned: int, requested: int) -> str:
    radius = 44.0
    circ = 2.0 * math.pi * radius
    frac = (returned / requested) if requested else 0.0
    dash = circ * min(frac, 1.0)
    label = f"{returned} of {requested} requested slots filled"
    ring = ""
    if dash > 0:
        ring = (
            f'<circle cx="60" cy="60" r="{radius}" fill="none" stroke="{HIT_COLOR}" '
            f'stroke-width="14" stroke-dasharray="{dash:.2f} {circ - dash:.2f}" '
            'transform="rotate(-90 60 60)"/>'
        )
    return (
        f'<svg class="wb-donut" viewBox="0 0 120 120" role="img" '
        f'aria-label="{escape(label)}">'
        f'<circle cx="60" cy="60" r="{radius}" fill="none" stroke="{TRACK}" stroke-width="14"/>'
        f"{ring}"
        f'<text x="60" y="62" text-anchor="middle" '
        f'font-family="Libre Baskerville, Georgia, serif" font-size="30" '
        f'font-weight="700" fill="{TEXT}">{returned}</text>'
        f'<text x="60" y="80" text-anchor="middle" font-size="10" '
        f'fill="{MUTED}" letter-spacing="0.04em">of {requested}</text>'
        "</svg>"
    )


def _histogram_svg(buckets: list[tuple[str, int]]) -> str:
    width = 300
    left = 12.0
    right = 288.0
    base = 118.0
    top = 20.0
    slot = (right - left) / len(buckets)
    bar_width = 32.0
    peak = max((count for _, count in buckets), default=0) or 1
    parts = [
        f'<line x1="{left:.0f}" y1="{base:.0f}" x2="{right:.0f}" y2="{base:.0f}" '
        f'stroke="{GRID}" stroke-width="1"/>'
    ]
    for index, (label, count) in enumerate(buckets):
        cx = left + slot * (index + 0.5)
        x = cx - bar_width / 2
        if count:
            bar_height = (base - top) * (count / peak)
            y = base - bar_height
            colour = ACCENT_ALT if count == peak else ACCENT
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_width:.1f}" '
                f'height="{bar_height:.1f}" rx="2" fill="{colour}"/>'
            )
            parts.append(
                f'<text x="{cx:.1f}" y="{y - 5:.1f}" text-anchor="middle" '
                f'font-size="11" font-weight="700" fill="{TEXT}">{count}</text>'
            )
        else:
            parts.append(
                f'<rect x="{x:.1f}" y="{base - 2:.1f}" width="{bar_width:.1f}" '
                f'height="2" fill="{TRACK}"/>'
            )
        parts.append(
            f'<text x="{cx:.1f}" y="{base + 15:.1f}" text-anchor="middle" '
            f'font-size="9.5" fill="{MUTED}">{escape(label)}</text>'
        )
    return (
        f'<svg class="wb-hist" viewBox="0 0 {width} 155" role="img" '
        'aria-label="Confidence distribution of returned hits">'
        + "".join(parts)
        + "</svg>"
    )


def _score_bars(rows: list[dict[str, str]], limit: int = 6) -> str:
    if not rows:
        return '<p class="wb-empty">No hits to score at this record type and confidence floor.</p>'
    scores = [_to_float(row.get("score")) for row in rows[:limit]]
    peak = max(scores) or 1.0
    items: list[str] = []
    for rank, (row, score) in enumerate(zip(rows[:limit], scores, strict=True), start=1):
        width = 100.0 * max(score, 0.0) / peak
        colour = ACCENT_ALT if rank == 1 else ACCENT
        doc_label = (row.get("citation") or row.get("doc_id") or "").split(":")[0]
        doc_html = escape(doc_label)
        items.append(
            '<div class="bar-row wb-score-row">'
            f'<span title="{doc_html}"><em class="wb-rank">{rank}</em>'
            f'<span class="wb-doc">{doc_html}</span></span>'
            f'<div class="track"><i style="width:{width:.1f}%;background:{colour}"></i></div>'
            f"<b>{score:.2f}</b></div>"
        )
    extra = ""
    if len(rows) > limit:
        extra = f'<p class="wb-more">+{len(rows) - limit} more hits in the grid below.</p>'
    return f'<div class="bars">{"".join(items)}</div>{extra}'


def _summary_html(
    rows: list[dict[str, str]],
    query: str,
    summary: dict[str, object],
    catalog: dict[str, dict[str, str]] | None,
) -> str:
    requested = int(summary["requested"])
    returned = int(summary["returned"])
    record_type = str(summary["record_type"])
    floor = float(summary["min_confidence"])
    type_label = "all record types" if record_type == "all" else record_type
    filter_line = f"{type_label} · min confidence {floor:.2f} · top {requested} requested"
    if returned:
        mean_value = f'{float(summary["mean_confidence"]):.2f}'
        top_value = f'{float(summary["top_score"]):.2f}'
        pill = '<span class="pill hit">live</span>'
    else:
        mean_value = "—"
        top_value = "—"
        pill = '<span class="pill miss">no hits</span>'
    breakdown = type_breakdown(rows, catalog)
    types_html = ""
    if breakdown:
        chips = "".join(
            f"<span>{escape(kind)} · {count}</span>" for kind, count in breakdown
        )
        types_html = f'<p class="live-types">Returned types {chips}</p>'
    query_html = escape(query) if query else "Waiting for a query"
    idle = "" if query else " is-idle"
    return (
        '<section class="live-summary">'
        '<div class="live-summary-main">'
        f"{pill}"
        "<div>"
        f'<p class="live-filter-kicker">Current query</p>'
        f'<p class="live-query{idle}">{query_html}</p>'
        f'<p class="live-filter">{escape(filter_line)}</p>'
        "</div>"
        "</div>"
        '<dl class="live-stats">'
        f'<div><dt>Returned</dt><dd>{returned} <small>/ {requested}</small></dd></div>'
        f"<div><dt>Mean confidence</dt><dd>{mean_value}</dd></div>"
        f"<div><dt>Top BM25</dt><dd>{top_value}</dd></div>"
        "</dl>"
        f"{types_html}"
        "</section>"
    )


def workbench_summary(
    rows: list[dict[str, str]],
    *,
    query: str,
    top_k: int,
    record_type: str | None = "all",
    min_confidence: float | None = 0.0,
    catalog: dict[str, dict[str, str]] | None = None,
) -> str:
    """Live summary strip plus idle hint. Shared by the workbench and boards."""
    query = (query or "").strip()
    summary = summarize_rows(
        rows,
        top_k,
        record_type=record_type,
        min_confidence=min_confidence,
    )
    summary_html = _summary_html(rows, query, summary, catalog)
    if not query:
        return (
            '<div class="wb-live">'
            f"{summary_html}"
            '<p class="empty-state wb-waiting">Live charts refresh as you type. '
            "Enter a query to fill the slots, score bars, and confidence spread.</p>"
            "</div>"
        )
    return f'<div class="wb-live">{summary_html}</div>'


def workbench_signal_band(
    rows: list[dict[str, str]],
    *,
    query: str,
    top_k: int,
    record_type: str | None = "all",
    min_confidence: float | None = 0.0,
) -> str:
    """Three chart cards tied to the live query. Empty until a query is typed."""
    query = (query or "").strip()
    if not query:
        return ""
    summary = summarize_rows(
        rows,
        top_k,
        record_type=record_type,
        min_confidence=min_confidence,
    )
    returned = int(summary["returned"])
    requested = int(summary["requested"])
    open_slots = int(summary["open_slots"])
    rate = 100.0 * float(summary["hit_rate"])
    donut_card = (
        '<article class="chart-card">'
        '<div class="wb-card-head"><h2>Top-k slots</h2>'
        f"<span>{rate:.0f}% filled</span></div>"
        '<div class="wb-donut-wrap">'
        f"{_donut_svg(returned, requested)}"
        '<ul class="wb-legend">'
        f'<li><span><i class="swatch" style="background:{HIT_COLOR}"></i>Hits returned</span>'
        f"<b>{returned}</b></li>"
        f'<li><span><i class="swatch" style="background:{TRACK}"></i>Open slots</span>'
        f"<b>{open_slots}</b></li>"
        "</ul>"
        "</div>"
        "</article>"
    )
    score_card = (
        '<article class="chart-card wb-score-card">'
        '<div class="wb-card-head"><h2>BM25 score by hit</h2>'
        f"<span>top {min(returned, 6)} shown</span></div>"
        f"{_score_bars(rows)}"
        "</article>"
    )
    buckets = confidence_buckets(rows)
    mean_label = (
        f'mean {float(summary["mean_confidence"]):.2f}' if returned else "no hits"
    )
    hist_body = (
        _histogram_svg(buckets)
        if returned
        else '<p class="wb-empty">No hits fall inside the current filters.</p>'
    )
    hist_card = (
        '<article class="chart-card wb-hist-card">'
        f'<div class="wb-card-head"><h2>Confidence spread</h2><span>{mean_label}</span></div>'
        f"{hist_body}"
        "</article>"
    )
    return (
        '<section class="signal-band" aria-label="Signal checks">'
        '<div class="band-head"><h3>Signal checks</h3>'
        f"<span>{returned} returned from {requested} requested slots</span></div>"
        f'<div class="workbench-charts">{donut_card}{score_card}{hist_card}</div>'
        "</section>"
    )


def workbench_boards(
    rows: list[dict[str, str]],
    *,
    query: str,
    top_k: int,
    record_type: str | None = "all",
    min_confidence: float | None = 0.0,
    catalog: dict[str, dict[str, str]] | None = None,
) -> str:
    """Summary strip plus three chart cards tied to the live query."""
    query = (query or "").strip()
    summary_html = workbench_summary(
        rows,
        query=query,
        top_k=top_k,
        record_type=record_type,
        min_confidence=min_confidence,
        catalog=catalog,
    )
    if not query:
        return summary_html
    summary_html = summary_html.replace('<div class="wb-live">', "", 1)
    summary_html = summary_html.removesuffix("</div>")
    band = workbench_signal_band(
        rows,
        query=query,
        top_k=top_k,
        record_type=record_type,
        min_confidence=min_confidence,
    )
    return f'<div class="wb-live">{summary_html}{band}</div>'
