"""Search workbench helpers. BM25 stays in loop.py."""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from document_retrieval_ops.excerpt import excerpt
from document_retrieval_ops.facets import facet_counts
from document_retrieval_ops.loop import (
    Hit,
    collection_stats,
    ingest_corpus,
    load_catalog,
    load_queries,
    retrieve,
    run_batch,
)
from document_retrieval_ops.suggest import rewritten_queries, suggest_terms

ROOT = Path(__file__).resolve().parents[2]


def record_types() -> list[str]:
    catalog = load_catalog()
    types = sorted({meta.get("record_type", "") for meta in catalog.values() if meta.get("record_type")})
    return types


def search_hits(
    query: str,
    top_k: int | None = 8,
    record_type: str | None = None,
    min_confidence: float | None = None,
) -> list[Hit]:
    return retrieve(
        query,
        ingest_corpus(),
        top_k=top_k,
        record_type=None if not record_type or record_type == "all" else record_type,
        min_confidence=min_confidence,
    )


def search_rows(
    query: str,
    top_k: int = 8,
    record_type: str | None = None,
    min_confidence: float | None = None,
    context: int | None = None,
    page: int = 1,
    page_size: int | None = None,
) -> list[dict[str, str]]:
    size = max(int(page_size or top_k), 1)
    number = max(int(page), 1)
    needed = number * size if page_size is not None else top_k
    hits = search_hits(query, top_k=needed, record_type=record_type, min_confidence=min_confidence)
    if page_size is not None or page > 1:
        start = (number - 1) * size
        hits = hits[start : start + size]
    return [_hit_row(hit, query, context) for hit in hits]


def search_all_rows(
    query: str,
    record_type: str | None = None,
    min_confidence: float | None = None,
) -> list[Hit]:
    return search_hits(query, top_k=None, record_type=record_type, min_confidence=min_confidence)


def search_facets(
    query: str,
    record_type: str | None = None,
    min_confidence: float | None = None,
) -> dict[str, list[tuple[str, int]]]:
    hits = search_all_rows(query, record_type=record_type, min_confidence=min_confidence)
    return facet_counts(hits, load_catalog())


def search_total(
    query: str,
    record_type: str | None = None,
    min_confidence: float | None = None,
) -> int:
    return len(search_all_rows(query, record_type=record_type, min_confidence=min_confidence))


def page_count(total: int, page_size: int) -> int:
    if total <= 0:
        return 0
    return math.ceil(total / max(page_size, 1))


def query_suggestions(query: str) -> list[dict[str, object]]:
    """Unknown terms with neighbours, plus whole rewritten queries."""
    _n, _avgdl, df = collection_stats(ingest_corpus())
    rows = suggest_terms(query, df)
    return {
        "terms": [{"term": term, "picks": picks} for term, picks in rows],
        "rewrites": rewritten_queries(query, df),
    }


def _hit_row(hit: Hit, query: str = "", context: int | None = None) -> dict[str, str]:
    snippet = hit.snippet.replace("\n", " ")
    if context is not None:
        snippet = excerpt(snippet, query, context)
    if len(snippet) > 240 and context is None:
        snippet = snippet[:237] + "..."
    return {
        "citation": hit.citation,
        "doc_id": hit.doc_id,
        "score": f"{hit.score:.4f}",
        "confidence": f"{hit.confidence:.2f}",
        "snippet": snippet,
    }


def batch_metrics() -> dict[str, object]:
    queries = load_queries()
    outcomes, summary = run_batch(queries, ingest_corpus(), load_catalog())
    hits = summary.hits
    misses = summary.misses
    total = hits + misses
    return {
        "queries": total,
        "hits": hits,
        "misses": misses,
        "hit_rate": round(hits / total, 3) if total else 0.0,
        "mean_confidence": summary.mean_confidence,
        "weakest": summary.weakest_id,
        "outcomes": outcomes,
    }


def rows_to_csv(rows: list[dict[str, str]], pinned: set[str] | None = None) -> str:
    if not rows:
        return ""
    marked = set(pinned or set())
    fields = [*rows[0].keys(), "pinned"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        out = dict(row)
        out["pinned"] = "yes" if row.get("citation") in marked else "no"
        writer.writerow(out)
    return buf.getvalue()


def catalog_size() -> dict[str, int]:
    passages = ingest_corpus()
    docs = {passage.doc_id for passage in passages}
    return {"documents": len(docs), "passages": len(passages)}
