"""Batch HTML opens with a desk close and miss next-actions."""

from document_retrieval_ops.loop import ingest_corpus, load_catalog, load_queries, run_batch, summarize_corpus
from document_retrieval_ops.report import render_report


def test_batch_report_has_desk_close() -> None:
    queries = load_queries()
    passages = ingest_corpus()
    outcomes, summary = run_batch(queries, passages, load_catalog())
    html = render_report(queries, outcomes, summary, corpus_stats=summarize_corpus(passages))
    assert "Desk close" in html
    assert "weakest query" in html
    assert "no type match" in html
    assert "Next:" in html
    assert html.find("Desk close") < html.find("Hit rate")
    assert ":root {{" not in html
