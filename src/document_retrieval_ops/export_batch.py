"""Batch export as JSONL, TSV, or CSV."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from document_retrieval_ops.loop import Hit, Miss


def write_batch_jsonl(
    rows: list[dict[str, object]],
    outcomes: list[tuple[str, list[Hit] | Miss]],
    path: Path,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for row, (query, outcome) in zip(rows, outcomes, strict=True):
        payload: dict[str, object] = {
            "query_id": str(row["id"]),
            "query": query,
        }
        if isinstance(outcome, Miss):
            payload["status"] = "miss"
            payload["reason"] = outcome.reason
        else:
            top = outcome[0]
            payload["status"] = "hit"
            payload["citation"] = top.citation
            payload["score"] = round(top.score, 4)
            payload["confidence"] = round(top.confidence, 2)
        lines.append(json.dumps(payload, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_batch_tsv(
    rows: list[dict[str, object]],
    outcomes: list[tuple[str, list[Hit] | Miss]],
    path: Path,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(
            ["query_id", "query", "status", "citation", "score", "confidence", "reason"]
        )
        for row, (query, outcome) in zip(rows, outcomes, strict=True):
            query_id = str(row["id"])
            if isinstance(outcome, Miss):
                writer.writerow([query_id, query, "miss", "", "", "", outcome.reason])
                continue
            top = outcome[0]
            writer.writerow(
                [
                    query_id,
                    query,
                    "hit",
                    top.citation,
                    f"{top.score:.4f}",
                    f"{top.confidence:.2f}",
                    "",
                ]
            )
    return path


def write_batch_csv(
    rows: list[dict[str, object]],
    outcomes: list[tuple[str, list[Hit] | Miss]],
    path: Path,
) -> Path:
    """One row per query and hit, with the miss reason on misses."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "query_id",
                "query",
                "status",
                "rank",
                "citation",
                "doc_id",
                "record_type",
                "score",
                "confidence",
                "snippet",
                "reason",
            ]
        )
        for row, (query, outcome) in zip(rows, outcomes, strict=True):
            query_id = str(row["id"])
            if isinstance(outcome, Miss):
                writer.writerow(
                    [query_id, query, "miss", "", "", "", "", "", "", "", outcome.reason]
                )
                continue
            for rank, hit in enumerate(outcome, start=1):
                writer.writerow(
                    [
                        query_id,
                        query,
                        "hit",
                        rank,
                        hit.citation,
                        hit.doc_id,
                        "",
                        f"{hit.score:.4f}",
                        f"{hit.confidence:.2f}",
                        " ".join(hit.snippet.split()),
                        "",
                    ]
                )
    return path
