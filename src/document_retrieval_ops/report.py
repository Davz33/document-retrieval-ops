"""Write a catalog-style HTML batch report a clerk can open in a browser."""

from __future__ import annotations

import html
from pathlib import Path

from document_retrieval_ops.dashboard_theme import DASHBOARD_CSS
from document_retrieval_ops.desk_charts import PALETTE, bars, chart_row, donut
from document_retrieval_ops.facets import catalog_facet_counts
from document_retrieval_ops.highlight import highlight_html
from document_retrieval_ops.loop import (
    BatchSummary,
    CorpusStats,
    Hit,
    Miss,
    collection_stats,
    ingest_corpus,
    load_catalog,
    tokenize,
)
from document_retrieval_ops.suggest import suggest_terms

ROOT = Path(__file__).resolve().parents[2]
REPORT_PATH = ROOT / ".demo-output" / "batch-report.html"

CSS = DASHBOARD_CSS
HIT_CAP = 3

MISS_NEXT = {
    "no type match": "Next: widen the record type, or file this as a catalogue miss.",
    "out of range": "Next: check the file-date window on the request.",
    "low confidence": "Next: a clerk should read the near hit before citing it.",
    "no term hit": "Next: try a shorter query, or mark the slip as not in the stacks.",
}


def _kpi(label: str, value: str, extra: str = "") -> str:
    cls = f"kpi {extra}".strip()
    return (
        f'<div class="{cls}"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{html.escape(value)}</div></div>'
    )


def _hit_block(query: str, hit: Hit, lead: bool) -> str:
    terms = set(tokenize(query))
    snippet = highlight_html(" ".join(hit.snippet.split()), terms)
    kind = "hit lead" if lead else "hit extra"
    return (
        f'<div class="{kind}">'
        f'<div class="cite">{html.escape(hit.citation)}</div>'
        f'<div class="meta">score={hit.score:.4f} · confidence={hit.confidence:.2f}</div>'
        f'<p class="snippet">{snippet}</p>'
        "</div>"
    )


def operator_close_html(summary: BatchSummary) -> str:
    weakest = summary.weakest_id if summary.weakest_id is not None else "none"
    if summary.queries == 0:
        return (
            '<section class="operator-close needs-human">'
            "<h2>Desk close</h2>"
            '<p class="verdict">No queries ran in this batch.</p>'
            '<p class="next">Next: load fixtures/queries.json and run '
            "<code>python -m document_retrieval_ops --batch --html</code>.</p>"
            "</section>"
        )
    tone = "needs-human" if summary.misses else ""
    verdict = (
        f"{summary.hits} of {summary.queries} queries cited a passage. "
        f"{summary.misses} missed. Mean confidence {summary.mean_confidence:.2f}."
    )
    if summary.misses:
        next_line = (
            f"A clerk should open the miss cards. Weakest top hit: {weakest}."
        )
    else:
        next_line = "Every query cited a passage. File the citations with the request."
    return (
        f'<section class="operator-close {tone}">'
        "<h2>Desk close</h2>"
        f'<p class="verdict">{html.escape(verdict)}</p>'
        f'<p class="next">{html.escape(next_line)}</p>'
        "</section>"
    )


def _facet_strip() -> str:
    """Corpus shelf counts from the catalog, shown once above the cards."""
    catalog = load_catalog()
    if not catalog:
        return ""
    facets = catalog_facet_counts(catalog)
    types = facets["record_type"]
    years = facets["year"]
    type_chips = "".join(
        f'<li><span>{html.escape(name)}</span><b>{count}</b></li>' for name, count in types
    )
    year_chips = "".join(
        f'<li><span>{html.escape(name)}</span><b>{count}</b></li>' for name, count in years[:6]
    )
    return (
        '<section class="facet-strip" aria-label="Corpus facets">'
        f'<div><h2>Record types in the catalogue</h2><ul class="facet-list">{type_chips}</ul></div>'
        f'<div><h2>File years</h2><ul class="facet-list">{year_chips}</ul></div>'
        "</section>"
    )


def _suggest_html(query: str, df: dict[str, int]) -> str:
    rows = suggest_terms(query, df)
    if not rows:
        return ""
    chips = "".join(
        f'<span class="sug-chip"><s>{html.escape(term)}</s> &rarr; '
        f'<b>{html.escape(" or ".join(picks))}</b></span>'
        for term, picks in rows
    )
    return f'<p class="suggest-line">Did you mean {chips}</p>'


def render_report(
    rows: list[dict[str, object]],
    outcomes: list[tuple[str, list[Hit] | Miss]],
    summary: BatchSummary,
    corpus_stats: CorpusStats | None = None,
) -> str:
    weakest = summary.weakest_id if summary.weakest_id is not None else "none"
    cards: list[str] = []
    _n, _avgdl, vocab_df = collection_stats(ingest_corpus())
    if not rows:
        cards.append(
            '<p class="empty-state">No query rows in this batch. '
            "fixtures/queries.json is empty or was not loaded.</p>"
        )
    for row, (query, outcome) in zip(rows, outcomes, strict=True):
        query_id = html.escape(str(row["id"]))
        qtext = html.escape(query)
        if isinstance(outcome, Miss):
            nxt = MISS_NEXT.get(outcome.reason, "Next: a clerk should read the miss reason.")
            suggest_line = _suggest_html(query, vocab_df)
            cards.append(
                '<article class="card">'
                f'<div class="row"><h2 class="query">{qtext}</h2>'
                '<span class="pill miss">miss</span></div>'
                f'<p class="meta">{query_id}</p>'
                f'<p class="miss-reason">{html.escape(outcome.reason)}</p>'
                f'<p class="miss-next">{html.escape(nxt)}</p>'
                f"{suggest_line}"
                "</article>"
            )
            continue
        shown = outcome[:HIT_CAP]
        hits_html = "".join(
            _hit_block(query, hit, lead=(index == 0)) for index, hit in enumerate(shown)
        )
        extra = ""
        if len(outcome) > HIT_CAP:
            extra = (
                f'<p class="meta">{len(outcome) - HIT_CAP} further hits kept off this card. '
                "The JSONL export still has them.</p>"
            )
        cards.append(
            '<article class="card">'
            f'<div class="row"><h2 class="query">{qtext}</h2>'
            '<span class="pill hit">hit</span></div>'
            f'<p class="meta">{query_id}</p>'
            f"{hits_html}{extra}"
            "</article>"
        )
    kpis = "".join(
        [
            _kpi("queries", str(summary.queries)),
            _kpi("hits", str(summary.hits), "hits"),
            _kpi("misses", str(summary.misses), "misses"),
            _kpi("mean confidence", f"{summary.mean_confidence:.2f}"),
            _kpi("weakest query", weakest, "weak"),
        ]
    )
    body = "\n".join(cards)
    stats_line = ""
    if corpus_stats is not None:
        stats_line = (
            f"<p class=\"sub\">Corpus: {corpus_stats.documents} documents · "
            f"{corpus_stats.passages} passages · {corpus_stats.vocab} indexed terms.</p>"
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Lindenhof Records Office</title>
  <style>{CSS}</style>
</head>
<body>
  <div class="wrap">
    <header class="topbar">
      <div>
        <div class="brand">Lindenhof records · search desk</div>
        <div class="kicker">Federal Register abstracts plus five golden files · 24 December 2026</div>
        <h1>Lindenhof Records Office</h1>
        <p class="sub">Cited passages from the records desk. Ranking is BM25 with phrase boost. Query terms are marked in each snippet.</p>
        {stats_line}
      </div>
      <div class="desk-meta"><span class="desk-chip">Public corpus</span></div>
    </header>
    {operator_close_html(summary)}
    <section class="kpis">{kpis}</section>
    {_facet_strip()}
    {chart_row(
        donut("Hit rate", [
            ("Hits", summary.hits, PALETTE["ok"]),
            ("Misses", summary.misses, PALETTE["bad"]),
        ]),
        bars("Batch outcomes", [
            ("Queries", summary.queries, PALETTE["accent"]),
            ("Hits", summary.hits, PALETTE["ok"]),
            ("Misses", summary.misses, PALETTE["bad"]),
        ]),
    )}
    {body}
    <footer>Invented policies and file names only. No live catalogue.</footer>
  </div>
</body>
</html>
"""


def write_batch_report(
    rows: list[dict[str, object]],
    outcomes: list[tuple[str, list[Hit] | Miss]],
    summary: BatchSummary,
    path: Path | None = None,
    corpus_stats: CorpusStats | None = None,
) -> Path:
    dest = path if path is not None else REPORT_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        render_report(rows, outcomes, summary, corpus_stats=corpus_stats),
        encoding="utf-8",
    )
    return dest
