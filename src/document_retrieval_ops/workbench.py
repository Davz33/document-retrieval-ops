"""Search workbench helpers. BM25 stays in loop.py."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from document_retrieval_ops.loop import (
    Hit,
    ingest_corpus,
    load_catalog,
    load_queries,
    retrieve,
    run_batch,
)

ROOT = Path(__file__).resolve().parents[2]


def record_types() -> list[str]:
    catalog = load_catalog()
    types = sorted({meta.get("record_type", "") for meta in catalog.values() if meta.get("record_type")})
    return types


def search_rows(
    query: str,
    top_k: int = 8,
    record_type: str | None = None,
    min_confidence: float | None = None,
) -> list[dict[str, str]]:
    hits = retrieve(
        query,
        ingest_corpus(),
        top_k=top_k,
        record_type=None if not record_type or record_type == "all" else record_type,
        min_confidence=min_confidence,
    )
    return [_hit_row(hit) for hit in hits]


def _hit_row(hit: Hit) -> dict[str, str]:
    snippet = hit.snippet.replace("\n", " ")
    if len(snippet) > 240:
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


def rows_to_csv(rows: list[dict[str, str]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def catalog_size() -> dict[str, int]:
    passages = ingest_corpus()
    docs = {passage.doc_id for passage in passages}
    return {"documents": len(docs), "passages": len(passages)}
