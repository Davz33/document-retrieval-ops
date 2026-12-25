#!/usr/bin/env python3
"""Pull U.S. Federal Register document abstracts into the corpus layout.

Source: federalregister.gov REST API (U.S. Government work — public domain).
Keeps the five golden Lindenhof files; adds one .txt per FR document.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "fixtures" / "corpus"
CATALOG = ROOT / "fixtures" / "catalog.json"
API = "https://www.federalregister.gov/api/v1/documents.json"

GOLDEN_IDS = {
    "doc-citation-guide",
    "doc-hold-notice",
    "doc-intake-checklist",
    "doc-reading-room",
    "doc-retention-policy",
}


def slug(doc_number: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9]+", "-", doc_number.strip().lower()).strip("-")
    return f"doc-fr-{base}"[:64]


def fetch_page(page: int, per_page: int) -> list[dict]:
    params = urllib.parse.urlencode(
        {
            "per_page": per_page,
            "page": page,
            "order": "newest",
            "fields[]": [
                "document_number",
                "title",
                "abstract",
                "publication_date",
                "type",
            ],
        },
        doseq=True,
    )
    request = urllib.request.Request(
        f"{API}?{params}",
        headers={"User-Agent": "document-retrieval-ops/1.0 (public corpus fetch)"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        payload = json.load(response)
    return list(payload.get("results", []))


def passage_body(title: str, abstract: str) -> str:
    title = (title or "").strip()
    abstract = (abstract or "").strip() or "(No abstract published.)"
    chunks = [title, "", abstract]
    return "\n".join(chunks)


def write_corpus(max_docs: int, pause_s: float) -> tuple[int, int]:
    CORPUS.mkdir(parents=True, exist_ok=True)
    existing = {p.stem for p in CORPUS.glob("*.txt")}
    documents = []
    added = 0
    page = 1
    per_page = 100
    while added < max_docs:
        rows = fetch_page(page, min(per_page, max_docs - added))
        if not rows:
            break
        for row in rows:
            doc_id = slug(str(row.get("document_number", f"row-{page}")))
            if doc_id in existing or doc_id in GOLDEN_IDS:
                continue
            text = passage_body(str(row.get("title", "")), str(row.get("abstract", "")))
            (CORPUS / f"{doc_id}.txt").write_text(text + "\n", encoding="utf-8")
            documents.append(
                {
                    "doc_id": doc_id,
                    "record_type": str(row.get("type", "document")).lower(),
                    "date": str(row.get("publication_date", ""))[:10],
                }
            )
            existing.add(doc_id)
            added += 1
            if added >= max_docs:
                break
        page += 1
        time.sleep(pause_s)

    golden_catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    merged = {d["doc_id"]: d for d in golden_catalog.get("documents", [])}
    for doc in documents:
        merged[doc["doc_id"]] = doc
    out = {"documents": sorted(merged.values(), key=lambda row: row["doc_id"])}
    CATALOG.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return added, len(out["documents"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-docs", type=int, default=350, help="FR docs to add")
    parser.add_argument("--pause", type=float, default=0.35, help="seconds between pages")
    args = parser.parse_args()
    before = len(list(CORPUS.glob("*.txt")))
    added, catalog_len = write_corpus(args.max_docs, args.pause)
    after = len(list(CORPUS.glob("*.txt")))
    print(f"corpus files: {before} -> {after} (added {added}, catalog {catalog_len})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())