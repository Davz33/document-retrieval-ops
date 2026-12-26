"""HTML panels for the live workbench: facets, suggestions, excerpts, pins."""

from __future__ import annotations

from html import escape

from document_retrieval_ops.highlight import highlight_html
from document_retrieval_ops.loop import tokenize

PIN_SNIPPET_CHARS = 170


def suggestion_panel(suggestions: dict[str, object], query: str) -> str:
    terms = suggestions.get("terms") or []
    rewrites = suggestions.get("rewrites") or []
    if not terms and not rewrites:
        return ""
    chips: list[str] = []
    for row in terms:  # type: ignore[union-attr]
        term = escape(str(row["term"]))
        picks = escape(" or ".join(str(p) for p in row["picks"]))
        chips.append(f'<span class="sug-pair"><s>{term}</s> &rarr; <b>{picks}</b></span>')
    rewrites_html = ""
    if rewrites:
        options = "".join(
            f'<li><code>{escape(str(text))}</code></li>' for text in rewrites
        )
        rewrites_html = f'<ul class="sug-rewrites">{options}</ul>'
    return (
        '<section class="sug-panel" aria-label="Query suggestions">'
        '<div class="sug-head"><span class="pill warn">did you mean</span>'
        f'<span class="sug-query">{escape(query)}</span></div>'
        f'<div class="sug-chips">{"".join(chips)}</div>'
        f"{rewrites_html}"
        '<p class="sug-hint">Pick a rewrite under Suggestions and press Apply.</p>'
        "</section>"
    )


def facet_panel(facets: dict[str, list[tuple[str, int]]], total: int) -> str:
    types = facets.get("record_type", [])
    years = facets.get("year", [])
    if not types and not years:
        return ""
    type_chips = "".join(
        f'<span class="facet-chip"><em>{escape(name)}</em><b>{count}</b></span>'
        for name, count in types
    )
    year_chips = "".join(
        f'<span class="facet-chip year"><em>{escape(name)}</em><b>{count}</b></span>'
        for name, count in years[:6]
    )
    return (
        '<section class="facet-panel" aria-label="Facet counts">'
        f'<div class="facet-group"><span class="facet-label">Types · {total} matched</span>'
        f'<div class="facet-chips">{type_chips}</div></div>'
        f'<div class="facet-group"><span class="facet-label">File year</span>'
        f'<div class="facet-chips">{year_chips}</div></div>'
        "</section>"
    )


def excerpt_panel(
    rows: list[dict[str, str]],
    query: str,
    pinned: set[str],
    page_label: str,
) -> str:
    if not rows:
        return ""
    terms = set(tokenize(query))
    cards: list[str] = []
    for rank, row in enumerate(rows, start=1):
        citation = row.get("citation", "")
        is_pinned = citation in pinned
        badge = '<span class="pill pinned">pinned</span>' if is_pinned else ""
        snippet = highlight_html(row.get("snippet", ""), terms)
        cards.append(
            '<article class="excerpt-row">'
            f'<div class="excerpt-head"><span class="excerpt-rank">{rank}</span>'
            f'<code class="excerpt-cite">{escape(citation)}</code>{badge}'
            f'<span class="excerpt-score">score {escape(row.get("score", ""))}'
            f' · conf {escape(row.get("confidence", ""))}</span></div>'
            f'<p class="excerpt-text">{snippet}</p>'
            "</article>"
        )
    return (
        '<section class="excerpt-panel" aria-label="Focused excerpts">'
        '<div class="wb-card-head"><h2>Focused excerpts</h2>'
        f"<span>{escape(page_label)}</span></div>"
        f'{"".join(cards)}'
        "</section>"
    )


def pinned_panel(pins: list[dict[str, str]]) -> str:
    if not pins:
        return (
            '<section class="pinned-panel empty" aria-label="Pinned citations">'
            '<div class="wb-card-head"><h2>Pinned citations</h2><span>0 pinned</span></div>'
            '<p class="pin-empty">Pin a hit to keep its citation while you change the query.</p>'
            "</section>"
        )
    cards: list[str] = []
    for pin in pins:
        snippet = pin.get("snippet", "")
        if len(snippet) > PIN_SNIPPET_CHARS:
            snippet = snippet[: PIN_SNIPPET_CHARS - 1] + "…"
        cards.append(
            '<article class="pin-card">'
            f'<div class="pin-head"><code>{escape(pin.get("citation", ""))}</code>'
            f'<span class="pin-query">from “{escape(pin.get("query", ""))}”</span></div>'
            f'<p class="pin-snippet">{escape(snippet)}</p>'
            "</article>"
        )
    return (
        '<section class="pinned-panel" aria-label="Pinned citations">'
        '<div class="wb-card-head"><h2>Pinned citations</h2>'
        f"<span>{len(pins)} pinned</span></div>"
        f'{"".join(cards)}'
        "</section>"
    )


def pager_html(page: int, pages: int, total: int, page_size: int) -> str:
    shown_page = page if pages else 0
    return (
        '<div class="pager" role="navigation" aria-label="Result pages">'
        f'<span class="pager-count">Page <b>{shown_page}</b> of {pages} · {total} hits</span>'
        f'<span class="pager-size">showing up to {page_size} per page</span>'
        "</div>"
    )
