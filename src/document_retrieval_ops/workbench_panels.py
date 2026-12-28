"""HTML panels for the live workbench: facets, suggestions, excerpts, pins."""

from __future__ import annotations

from html import escape

from document_retrieval_ops.highlight import highlight_html
from document_retrieval_ops.loop import tokenize

PIN_SNIPPET_CHARS = 170

TYPE_TONES = {
    "policy": "oxblood",
    "rule": "forest",
    "proposed rule": "brass",
    "notice": "steel",
    "guide": "forest",
    "checklist": "plum",
}


def _type_tone(name: str) -> str:
    return TYPE_TONES.get(name.lower(), "plum")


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


def facet_panel(
    facets: dict[str, list[tuple[str, int]]],
    total: int,
    active_record_type: str = "all",
) -> str:
    types = facets.get("record_type", [])
    years = facets.get("year", [])
    if not types and not years:
        return ""
    active = (active_record_type or "all").lower()
    type_chips = "".join(
        f'<span class="facet-chip{" is-active" if name.lower() == active else ""}">'
        f"<em>{escape(name)}</em><b>{count}</b></span>"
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
        '<div class="facet-group"><span class="facet-label">File year</span>'
        f'<div class="facet-chips">{year_chips}</div></div>'
        "</section>"
    )


def _split_citation(citation: str) -> tuple[str, str]:
    if "#" in citation:
        doc_id, fragment = citation.split("#", 1)
        return doc_id, "#" + fragment
    return citation, ""


def _cite_html(citation: str) -> str:
    doc_id, fragment = _split_citation(citation)
    frag_html = f'<span class="cite-frag">{escape(fragment)}</span>' if fragment else ""
    return f'<code class="excerpt-cite"><span class="cite-doc">{escape(doc_id)}</span>{frag_html}</code>'


def _confidence_meter(value: str) -> str:
    try:
        pct = min(max(float(value), 0.0), 1.0) * 100.0
    except (TypeError, ValueError):
        pct = 0.0
    return (
        f'<span class="conf-meter" aria-hidden="true"><i style="width:{pct:.0f}%"></i></span>'
    )


def excerpt_panel(
    rows: list[dict[str, str]],
    query: str,
    pinned: set[str],
    page_label: str,
    catalog: dict[str, dict[str, str]] | None = None,
) -> str:
    if not rows:
        return ""
    meta = catalog or {}
    terms = set(tokenize(query))
    cards: list[str] = []
    for rank, row in enumerate(rows, start=1):
        citation = row.get("citation", "")
        is_pinned = citation in pinned
        badge = '<span class="pill pinned">pinned</span>' if is_pinned else ""
        info = meta.get(row.get("doc_id", ""), {})
        record_type = str(info.get("record_type", ""))
        year = str(info.get("date", ""))[:4]
        tags = ""
        if record_type:
            tags += (
                f'<span class="record-tag tone-{_type_tone(record_type)}">'
                f"{escape(record_type)}</span>"
            )
        if year:
            tags += f'<span class="record-tag year">{escape(year)}</span>'
        snippet = highlight_html(row.get("snippet", ""), terms)
        pinned_cls = " is-pinned" if is_pinned else ""
        cards.append(
            f'<article class="excerpt-row{pinned_cls}" data-citation="{escape(citation)}">'
            f'<span class="excerpt-rank">{rank:02d}</span>'
            "<div>"
            f'<div class="excerpt-head">{_cite_html(citation)}{tags}{badge}'
            f'<span class="excerpt-score">{_confidence_meter(row.get("confidence", ""))}'
            f'<span>score <b>{escape(row.get("score", ""))}</b> · '
            f'conf {escape(row.get("confidence", ""))}</span></span></div>'
            f'<p class="excerpt-text">{snippet}</p>'
            "</div>"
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
        score = str(pin.get("score", "")).strip()
        conf = str(pin.get("confidence", "")).strip()
        meta_bits = []
        if score:
            meta_bits.append(f"score {escape(score)}")
        if conf:
            meta_bits.append(f"conf {escape(conf)}")
        meta_html = (
            f'<span class="pin-query">{" · ".join(meta_bits)}</span>' if meta_bits else ""
        )
        cards.append(
            '<article class="pin-card">'
            f'<div class="pin-head"><code>{escape(pin.get("citation", ""))}</code>'
            f'<span class="pin-query">from “{escape(pin.get("query", ""))}”</span>'
            f"{meta_html}</div>"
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
    dots: list[str] = []
    if 1 < pages <= 9:
        for number in range(1, pages + 1):
            cls = " is-current" if number == shown_page else ""
            dots.append(f'<span class="page-dot{cls}"></span>')
    elif pages > 9:
        dots.append(f'<span class="page-dot is-current"></span>')
        dots.append(f'<span class="page-gap">{shown_page} / {pages}</span>')
    dots_html = f'<span class="pager-dots" aria-hidden="true">{"".join(dots)}</span>' if dots else ""
    return (
        '<div class="pager" role="navigation" aria-label="Result pages">'
        f'<span class="pager-count">Page <b>{shown_page}</b> of {pages} · {total} hits{dots_html}</span>'
        f'<span class="pager-size">showing up to {page_size} per page</span>'
        "</div>"
    )
