import json
from pathlib import Path

from document_retrieval_ops.loop import (
    format_miss,
    format_summary,
    ingest_corpus,
    load_catalog,
    load_queries,
    miss_reason,
    run_batch,
    run_query,
    Miss,
)

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ROOT / "fixtures" / "queries.json"


def test_golden_retention_query_cites_policy() -> None:
    golden = next(q for q in load_queries(QUERIES) if q.get("golden"))
    hits = run_query(str(golden["query"]))
    assert hits, "golden query returned no hits"
    top = hits[0]
    assert top.doc_id == golden["expect_doc_id"]
    assert golden["expect_snippet_contains"] in top.snippet.lower()
    assert top.citation.startswith(str(golden["expect_doc_id"]))


def test_proximity_window_requires_terms_inside_span() -> None:
    wide = run_query("signed contracts kept", window=12)
    assert wide
    top = wide[0]
    assert top.doc_id == "doc-retention-policy"
    assert top.span_start is not None and top.span_end is not None
    assert top.citation == (
        f"{top.doc_id}#{top.passage_index}:{top.span_start}-{top.span_end}"
    )
    width = top.span_end - top.span_start + 1
    assert width <= 12
    tight = run_query("signed contracts kept", window=width - 1)
    assert all(hit.doc_id != "doc-retention-policy" or hit.passage_index != top.passage_index for hit in tight)


def test_confidence_is_query_term_overlap() -> None:
    hits = run_query("how long are signed contracts kept")
    top = hits[0]
    # long / signed / contracts / kept — "long" is not in the passage
    assert top.confidence == 0.75
    phrase = run_query("signed contracts kept", window=12)
    assert phrase[0].confidence == 1.0


def test_type_and_date_filters_run_before_ranking() -> None:
    open_hits = run_query("reading room open tuesday", record_type="notice")
    assert open_hits and open_hits[0].doc_id == "doc-reading-room"
    wrong_type = run_query("reading room open tuesday", record_type="policy")
    assert all(hit.doc_id != "doc-reading-room" for hit in wrong_type)
    in_range = run_query(
        "signed contracts kept",
        record_type="policy",
        date_from="2019-01-01",
        date_to="2019-12-31",
    )
    assert in_range and in_range[0].doc_id == "doc-retention-policy"
    late = run_query(
        "signed contracts kept",
        date_from="2022-01-01",
        date_to="2024-01-01",
    )
    assert all(hit.doc_id != "doc-retention-policy" for hit in late)


def test_missing_citation_names_the_reason() -> None:
    passages = ingest_corpus()
    catalog = load_catalog()
    assert (
        miss_reason("reading room hours", passages, catalog, record_type="ledger")
        == "no type match"
    )
    assert (
        miss_reason(
            "lindenhof retention seven years signed contracts kept",
            passages,
            catalog,
            record_type="policy",
            date_from="2024-01-01",
            date_to="2024-12-31",
        )
        == "out of range"
    )
    assert miss_reason("zebra quilt", passages, catalog) == "no term hit"
    assert miss_reason("signed contracts kept", passages, catalog) is None
    for row in load_queries(QUERIES):
        if "expect_miss" not in row:
            continue
        reason = miss_reason(
            str(row["query"]),
            passages,
            catalog,
            record_type=row.get("record_type"),  # type: ignore[arg-type]
            date_from=row.get("date_from"),  # type: ignore[arg-type]
            date_to=row.get("date_to"),  # type: ignore[arg-type]
        )
        assert reason == row["expect_miss"]
        line = format_miss(Miss(str(row["id"]), str(row["query"]), str(reason)))
        assert line.startswith(f"missing\t{row['id']}\t{reason}\t")


def test_batch_summary_counts_hits_and_names_weakest() -> None:
    _, summary = run_batch(load_queries(QUERIES), ingest_corpus(), load_catalog())
    assert summary.queries == 5
    assert summary.hits == 2
    assert summary.misses == 3
    assert abs(summary.mean_confidence - 0.625) < 0.001
    assert summary.weakest_id == "q-reading-room"
    line = format_summary(summary)
    assert line == (
        "summary\tqueries=5\thits=2\tmisses=3\t"
        "mean_confidence=0.62\tweakest=q-reading-room"
    )


def test_queries_file_lists_golden_case() -> None:
    payload = json.loads(QUERIES.read_text(encoding="utf-8"))
    ids = [row["id"] for row in payload["queries"]]
    assert "q-contract-retention" in ids
