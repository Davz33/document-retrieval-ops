"""Inline SVG and CSS charts for desk screenshots. No JavaScript."""

from __future__ import annotations

from html import escape

PALETTE = {
    "ok": "#2c6a52",
    "warn": "#9a6418",
    "bad": "#8e2f2a",
    "accent": "#1f4d3a",
    "alt": "#923a28",
    "muted": "#8a7c66",
}
TRACK = "#e3d6ba"


def donut(title: str, slices: list[tuple[str, float, str]]) -> str:
    total = sum(max(value, 0) for _, value, _ in slices) or 1.0
    rings = []
    legend = []
    offset = 25.0
    for label, value, color in slices:
        pct = 100.0 * max(value, 0) / total
        rings.append(
            f'<circle cx="21" cy="21" r="15.915" fill="transparent" '
            f'stroke="{escape(color)}" stroke-width="4.2" '
            f'stroke-dasharray="{pct:.2f} {100 - pct:.2f}" '
            f'stroke-dashoffset="{offset:.2f}"></circle>'
        )
        offset -= pct
        legend.append(
            "<li><span><i class='swatch' style='background:"
            f"{escape(color)}'></i>{escape(label)}</span>"
            f"<b>{int(value) if float(value).is_integer() else f'{value:.2f}'}</b></li>"
        )
    svg = (
        '<svg class="donut" viewBox="0 0 42 42" aria-hidden="true">'
        '<circle cx="21" cy="21" r="15.915" fill="transparent" '
        f'stroke="{TRACK}" stroke-width="4.2"></circle>'
        + "".join(rings)
        + "</svg>"
    )
    return (
        f'<article class="chart-card"><h2>{escape(title)}</h2>'
        f'<div class="donut-wrap">{svg}<ul class="legend">{"".join(legend)}</ul></div>'
        "</article>"
    )


def bars(title: str, rows: list[tuple[str, float, str]], unit: str = "") -> str:
    peak = max((max(value, 0) for _, value, _ in rows), default=1.0) or 1.0
    items = []
    for label, value, color in rows:
        width = 100.0 * max(value, 0) / peak
        shown = f"{value:,.0f}{unit}" if value >= 10 else f"{value:g}{unit}"
        items.append(
            "<div class='bar-row'>"
            f"<span>{escape(label)}</span>"
            f"<div class='track'><i style='width:{width:.1f}%;background:{escape(color)}'></i></div>"
            f"<b>{escape(shown)}</b></div>"
        )
    return (
        f'<article class="chart-card"><h2>{escape(title)}</h2>'
        f'<div class="bars">{"".join(items)}</div></article>'
    )


def chart_row(left: str, right: str) -> str:
    return f'<section class="charts">{left}{right}</section>'
