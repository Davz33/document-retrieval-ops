"""Search workbench helpers and live chart aggregation."""

from document_retrieval_ops.loop import load_catalog
from document_retrieval_ops.workbench import batch_metrics, catalog_size, search_rows
from document_retrieval_ops.workbench_charts import (
    confidence_buckets,
    summarize_rows,
    type_breakdown,
    workbench_boards,
)


def test_search_returns_citations() -> None:
    rows = search_rows("signed contracts kept", top_k=5)
    assert rows
    assert "citation" in rows[0]
    assert rows[0]["doc_id"]


def test_batch_hit_rate() -> None:
    metrics = batch_metrics()
    assert metrics["queries"] >= 1
    assert 0 <= float(metrics["hit_rate"]) <= 1
    size = catalog_size()
    assert size["documents"] >= 5
    assert size["passages"] >= size["documents"]


def test_summarize_rows_reports_slots_and_means() -> None:
    rows = [
        {"doc_id": "a", "score": "10.5000", "confidence": "1.00"},
        {"doc_id": "b", "score": "4.2500", "confidence": "0.50"},
    ]
    summary = summarize_rows(rows, top_k=5, record_type="policy", min_confidence=0.25)
    assert summary["returned"] == 2
    assert summary["requested"] == 5
    assert summary["open_slots"] == 3
    assert summary["hit_rate"] == 0.4
    assert summary["mean_confidence"] == 0.75
    assert summary["top_score"] == 10.5
    assert summary["record_type"] == "policy"
    assert summary["min_confidence"] == 0.25


def test_summarize_rows_handles_empty_and_bad_numbers() -> None:
    empty = summarize_rows([], top_k=4, record_type="all", min_confidence=0)
    assert empty["returned"] == 0
    assert empty["open_slots"] == 4
    assert empty["hit_rate"] == 0.0
    assert empty["mean_confidence"] == 0.0
    assert empty["top_score"] == 0.0
    noisy = summarize_rows([{"doc_id": "x", "score": "", "confidence": "n/a"}], top_k=2)
    assert noisy["returned"] == 1
    assert noisy["mean_confidence"] == 0.0


def test_confidence_buckets_cover_edges() -> None:
    rows = [
        {"confidence": "0.00"},
        {"confidence": "0.20"},
        {"confidence": "0.75"},
        {"confidence": "1.00"},
        {"confidence": "1.40"},
    ]
    assert confidence_buckets(rows) == [
        ("0-.2", 1),
        (".2-.4", 1),
        (".4-.6", 0),
        (".6-.8", 1),
        (".8-1", 2),
    ]


def test_type_breakdown_uses_catalog() -> None:
    catalog = load_catalog()
    rows = search_rows("signed contracts kept", top_k=8, record_type="notice")
    breakdown = type_breakdown(rows, catalog)
    assert breakdown
    assert sum(count for _, count in breakdown) == len(rows)
    assert breakdown[0][0] == "notice"


def test_live_boards_render_for_query_and_filters() -> None:
    rows = search_rows("signed contracts kept", top_k=8)
    html = workbench_boards(
        rows,
        query="signed contracts kept",
        top_k=8,
        record_type="all",
        min_confidence=0,
        catalog=load_catalog(),
    )
    assert "live-summary" in html
    assert "workbench-charts" in html
    assert "wb-donut" in html
    assert "wb-hist" in html
    assert "doc-retention-policy" in html
    assert "{{" not in html
    strict = workbench_boards(
        [],
        query="signed contracts kept",
        top_k=8,
        record_type="policy",
        min_confidence=0.9,
    )
    assert "no hits" in strict
    assert "No hits fall inside" in strict
    assert ">0</text>" in strict
    assert ">8<" in strict
