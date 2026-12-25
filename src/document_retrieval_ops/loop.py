"""Ingest a text corpus, retrieve passages, and cite document ids.

Scoring is Okapi BM25. No model is called.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from document_retrieval_ops.highlight import highlight_terminal
from document_retrieval_ops.scoring import (
    bm25_term_explains,
    format_explain_lines,
    phrase_bigram_boost,
)

ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = ROOT / "fixtures" / "corpus"
QUERIES_PATH = ROOT / "fixtures" / "queries.json"
CATALOG_PATH = ROOT / "fixtures" / "catalog.json"

# Lucene / Elasticsearch defaults. k1 saturates term frequency; b scales length.
K1 = 1.2
B = 0.75

TOKEN_RE = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "for",
        "how",
        "in",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
    }
)


@dataclass(frozen=True)
class Passage:
    doc_id: str
    index: int
    text: str


@dataclass(frozen=True)
class Miss:
    query_id: str
    query: str
    reason: str


@dataclass(frozen=True)
class Hit:
    doc_id: str
    passage_index: int
    score: float
    snippet: str
    span_start: int | None = None
    span_end: int | None = None
    confidence: float = 0.0

    @property
    def citation(self) -> str:
        base = f"{self.doc_id}#{self.passage_index}"
        if self.span_start is None or self.span_end is None:
            return base
        return f"{base}:{self.span_start}-{self.span_end}"


def tokenize(text: str) -> list[str]:
    return [tok for tok in TOKEN_RE.findall(text.lower()) if tok not in STOPWORDS]


def split_passages(text: str) -> list[str]:
    chunks = re.split(r"\n\s*\n", text.strip())
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def load_catalog(path: Path | None = None) -> dict[str, dict[str, str]]:
    src = path if path is not None else CATALOG_PATH
    if not src.is_file():
        return {}
    payload = json.loads(src.read_text(encoding="utf-8"))
    catalog: dict[str, dict[str, str]] = {}
    for row in payload["documents"]:
        catalog[str(row["doc_id"])] = {
            "record_type": str(row["record_type"]),
            "date": str(row["date"]),
        }
    return catalog


def passage_allowed(
    passage: Passage,
    catalog: dict[str, dict[str, str]],
    record_type: str | None,
    date_from: str | None,
    date_to: str | None,
) -> bool:
    if record_type is None and date_from is None and date_to is None:
        return True
    meta = catalog.get(passage.doc_id)
    if meta is None:
        return False
    if record_type is not None and meta["record_type"] != record_type:
        return False
    filed = meta["date"]
    if date_from is not None and filed < date_from:
        return False
    if date_to is not None and filed > date_to:
        return False
    return True


def ingest_corpus(corpus_dir: Path | None = None) -> list[Passage]:
    root = corpus_dir if corpus_dir is not None else CORPUS_DIR
    passages: list[Passage] = []
    for path in sorted(root.glob("*.txt")):
        doc_id = path.stem
        body = path.read_text(encoding="utf-8")
        for index, text in enumerate(split_passages(body)):
            passages.append(Passage(doc_id=doc_id, index=index, text=text))
    return passages


def unique_terms(terms: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for term in terms:
        if term in seen:
            continue
        seen.add(term)
        ordered.append(term)
    return ordered


def term_positions(tokens: list[str]) -> dict[str, list[int]]:
    positions: dict[str, list[int]] = {}
    for index, token in enumerate(tokens):
        positions.setdefault(token, []).append(index)
    return positions


def tightest_span(
    positions: dict[str, list[int]], terms: list[str]
) -> tuple[int, int] | None:
    """Smallest token span that holds one hit of each term that appears."""
    needed = [term for term in unique_terms(terms) if positions.get(term)]
    if not needed:
        return None
    lists = [positions[term] for term in needed]
    pointers = [0] * len(lists)
    current = [items[0] for items in lists]
    best: tuple[int, int, int] | None = None
    while True:
        start_at = min(range(len(current)), key=current.__getitem__)
        end_at = max(range(len(current)), key=current.__getitem__)
        start = current[start_at]
        end = current[end_at]
        width = end - start
        if best is None or width < best[0] or (width == best[0] and start < best[1]):
            best = (width, start, end)
        pointers[start_at] += 1
        if pointers[start_at] >= len(lists[start_at]):
            break
        current[start_at] = lists[start_at][pointers[start_at]]
    assert best is not None
    return best[1], best[2]


def covers_window(span: tuple[int, int] | None, terms: list[str], positions: dict[str, list[int]], window: int) -> bool:
    needed = unique_terms(terms)
    if not needed or span is None:
        return False
    if any(not positions.get(term) for term in needed):
        return False
    start, end = span
    return (end - start + 1) <= window


def term_confidence(query_terms: list[str], snippet: str) -> float:
    needed = unique_terms(query_terms)
    if not needed:
        return 0.0
    present = set(tokenize(snippet))
    found = sum(1 for term in needed if term in present)
    return found / len(needed)


def collection_stats(
    passages: list[Passage],
) -> tuple[int, float, dict[str, int]]:
    df: dict[str, int] = {}
    total_len = 0
    for passage in passages:
        tokens = tokenize(passage.text)
        total_len += len(tokens)
        for term in set(tokens):
            df[term] = df.get(term, 0) + 1
    n_docs = len(passages)
    avgdl = (total_len / n_docs) if n_docs else 0.0
    return n_docs, avgdl, df


@dataclass(frozen=True)
class CorpusStats:
    documents: int
    passages: int
    vocab: int


def summarize_corpus(passages: list[Passage]) -> CorpusStats:
    doc_ids = {passage.doc_id for passage in passages}
    n_docs, _avgdl, df = collection_stats(passages)
    return CorpusStats(documents=len(doc_ids), passages=n_docs, vocab=len(df))


def bm25_idf(n_docs: int, df: int) -> float:
    return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))


def bm25_score(
    query_terms: list[str],
    tokens: list[str],
    n_docs: int,
    avgdl: float,
    df: dict[str, int],
    k1: float = K1,
    b: float = B,
) -> float:
    if not query_terms or not tokens or n_docs <= 0 or avgdl <= 0:
        return 0.0
    counts: dict[str, int] = {}
    for tok in tokens:
        counts[tok] = counts.get(tok, 0) + 1
    dl = len(tokens)
    score = 0.0
    for term in unique_terms(query_terms):
        tf = counts.get(term, 0)
        if tf == 0:
            continue
        idf = bm25_idf(n_docs, df.get(term, 0))
        denom = tf + k1 * (1.0 - b + b * dl / avgdl)
        score += idf * (tf * (k1 + 1.0)) / denom
    return score


def _apply_min_confidence(hits: list[Hit], min_confidence: float | None) -> list[Hit]:
    if min_confidence is None:
        return hits
    return [hit for hit in hits if hit.confidence >= min_confidence]


def retrieve(
    query: str,
    passages: list[Passage] | None = None,
    top_k: int = 3,
    window: int | None = None,
    record_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    catalog: dict[str, dict[str, str]] | None = None,
    min_confidence: float | None = None,
    phrase_boost: bool = True,
) -> list[Hit]:
    indexed = passages if passages is not None else ingest_corpus()
    meta = catalog if catalog is not None else load_catalog()
    indexed = [
        passage
        for passage in indexed
        if passage_allowed(passage, meta, record_type, date_from, date_to)
    ]
    n_docs, avgdl, df = collection_stats(indexed)
    query_terms = tokenize(query)
    hits: list[Hit] = []
    for passage in indexed:
        tokens = tokenize(passage.text)
        positions = term_positions(tokens)
        span = tightest_span(positions, query_terms)
        if window is not None and not covers_window(span, query_terms, positions, window):
            continue
        score = bm25_score(query_terms, tokens, n_docs, avgdl, df)
        if phrase_boost:
            score += phrase_bigram_boost(query_terms, tokens)
        if score <= 0:
            continue
        start, end = (None, None) if span is None else span
        hits.append(
            Hit(
                doc_id=passage.doc_id,
                passage_index=passage.index,
                score=score,
                snippet=passage.text,
                span_start=start,
                span_end=end,
                confidence=term_confidence(query_terms, passage.text),
            )
        )
    hits.sort(key=lambda hit: (-hit.score, hit.doc_id, hit.passage_index))
    hits = hits[:top_k]
    return _apply_min_confidence(hits, min_confidence)


def run_query(
    query: str,
    corpus_dir: Path | None = None,
    top_k: int = 3,
    window: int | None = None,
    record_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    catalog_path: Path | None = None,
    min_confidence: float | None = None,
    phrase_boost: bool = True,
) -> list[Hit]:
    return retrieve(
        query,
        ingest_corpus(corpus_dir),
        top_k=top_k,
        window=window,
        record_type=record_type,
        date_from=date_from,
        date_to=date_to,
        catalog=load_catalog(catalog_path),
        min_confidence=min_confidence,
        phrase_boost=phrase_boost,
    )


def miss_reason(
    query: str,
    passages: list[Passage],
    catalog: dict[str, dict[str, str]],
    window: int | None = None,
    record_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_confidence: float | None = None,
    phrase_boost: bool = True,
) -> str | None:
    hits = retrieve(
        query,
        passages,
        top_k=1,
        window=window,
        record_type=record_type,
        date_from=date_from,
        date_to=date_to,
        catalog=catalog,
        min_confidence=min_confidence,
        phrase_boost=phrase_boost,
    )
    if hits:
        return None
    if min_confidence is not None:
        relaxed = retrieve(
            query,
            passages,
            top_k=1,
            window=window,
            record_type=record_type,
            date_from=date_from,
            date_to=date_to,
            catalog=catalog,
            min_confidence=None,
            phrase_boost=phrase_boost,
        )
        if relaxed:
            return "low confidence"
    pool = passages
    if record_type is not None:
        pool = [
            passage
            for passage in pool
            if passage_allowed(passage, catalog, record_type, None, None)
        ]
        if not pool:
            return "no type match"
    if date_from is not None or date_to is not None:
        pool = [
            passage
            for passage in pool
            if passage_allowed(passage, catalog, None, date_from, date_to)
        ]
        if not pool:
            return "out of range"
    return "no term hit"


def format_miss(miss: Miss) -> str:
    return f"missing\t{miss.query_id}\t{miss.reason}\t{miss.query}"


def load_queries(path: Path | None = None) -> list[dict[str, object]]:
    src = path if path is not None else QUERIES_PATH
    payload = json.loads(src.read_text(encoding="utf-8"))
    return list(payload["queries"])


@dataclass(frozen=True)
class BatchSummary:
    queries: int
    hits: int
    misses: int
    mean_confidence: float
    weakest_id: str | None


def _optional_str(row: dict[str, object], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    return str(value)


def _optional_int(row: dict[str, object], key: str) -> int | None:
    value = row.get(key)
    if value is None:
        return None
    return int(str(value))


def explain_hit(
    query: str,
    hit: Hit,
    passages: list[Passage],
    catalog: dict[str, dict[str, str]],
    record_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    phrase_boost: bool = True,
) -> list[str]:
    pool = [
        passage
        for passage in passages
        if passage_allowed(passage, catalog, record_type, date_from, date_to)
    ]
    n_docs, avgdl, df = collection_stats(pool)
    passage = next(
        item
        for item in pool
        if item.doc_id == hit.doc_id and item.index == hit.passage_index
    )
    query_terms = tokenize(query)
    tokens = tokenize(passage.text)
    lines = format_explain_lines(
        bm25_term_explains(query_terms, tokens, n_docs, avgdl, df)
    )
    if phrase_boost:
        boost = phrase_bigram_boost(query_terms, tokens)
        if boost > 0:
            lines.append(f"explain\tphrase_boost\tcontrib={boost:.4f}")
    return lines


def run_batch(
    rows: list[dict[str, object]],
    passages: list[Passage],
    catalog: dict[str, dict[str, str]],
    top_k: int = 3,
    min_confidence: float | None = None,
    phrase_boost: bool = True,
) -> tuple[list[tuple[str, list[Hit] | Miss]], BatchSummary]:
    outcomes: list[tuple[str, list[Hit] | Miss]] = []
    confidences: list[tuple[str, float]] = []
    misses = 0
    for row in rows:
        query_id = str(row["id"])
        query = str(row["query"])
        window = _optional_int(row, "window")
        record_type = _optional_str(row, "record_type")
        date_from = _optional_str(row, "date_from")
        date_to = _optional_str(row, "date_to")
        hits = retrieve(
            query,
            passages,
            top_k=top_k,
            window=window,
            record_type=record_type,
            date_from=date_from,
            date_to=date_to,
            catalog=catalog,
            min_confidence=min_confidence,
            phrase_boost=phrase_boost,
        )
        if hits:
            outcomes.append((query, hits))
            confidences.append((query_id, hits[0].confidence))
            continue
        reason = miss_reason(
            query,
            passages,
            catalog,
            window=window,
            record_type=record_type,
            date_from=date_from,
            date_to=date_to,
            min_confidence=min_confidence,
            phrase_boost=phrase_boost,
        )
        misses += 1
        outcomes.append((query, Miss(query_id, query, reason or "no term hit")))
    weakest_id = None
    mean = 0.0
    if confidences:
        mean = sum(score for _, score in confidences) / len(confidences)
        weakest_id = min(confidences, key=lambda item: (item[1], item[0]))[0]
    summary = BatchSummary(
        queries=len(rows),
        hits=len(confidences),
        misses=misses,
        mean_confidence=mean,
        weakest_id=weakest_id,
    )
    return outcomes, summary


def format_summary(summary: BatchSummary) -> str:
    weakest = summary.weakest_id if summary.weakest_id is not None else "none"
    return (
        f"summary\tqueries={summary.queries}\thits={summary.hits}\t"
        f"misses={summary.misses}\tmean_confidence={summary.mean_confidence:.2f}\t"
        f"weakest={weakest}"
    )


def format_hit(hit: Hit, query: str = "") -> str:
    snippet = " ".join(hit.snippet.split())
    if query:
        snippet = highlight_terminal(snippet, set(tokenize(query)))
    return (
        f"{hit.citation}\tscore={hit.score:.4f}\t"
        f"confidence={hit.confidence:.2f}\t{snippet}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="document_retrieval_ops",
        description="Retrieve cited snippets from the fictional corpus.",
    )
    parser.add_argument("query", nargs="?", help="query text")
    parser.add_argument("--corpus", type=Path, default=None)
    parser.add_argument("--catalog", type=Path, default=None)
    parser.add_argument("--queries", type=Path, default=None)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--type", dest="record_type", default=None)
    parser.add_argument("--from", dest="date_from", default=None, help="ISO date, inclusive")
    parser.add_argument("--to", dest="date_to", default=None, help="ISO date, inclusive")
    parser.add_argument(
        "--window",
        type=int,
        default=None,
        help="keep a hit only when every query term sits inside this many tokens",
    )
    parser.add_argument(
        "--golden",
        action="store_true",
        help="run the golden query from fixtures/queries.json",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="run every query in fixtures/queries.json and print a summary",
    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="write .demo-output/batch-report.html",
    )
    parser.add_argument(
        "--counts",
        action="store_true",
        help="print only the batch summary, or the hit count for one query",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        metavar="RATIO",
        help="drop hits whose term-coverage confidence is below this ratio (0–1)",
    )
    parser.add_argument(
        "--no-phrase-boost",
        action="store_true",
        help="disable the consecutive-query bigram score boost",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="print per-term BM25 contributions for each hit",
    )
    parser.add_argument(
        "--export-jsonl",
        type=Path,
        default=None,
        metavar="PATH",
        help="write batch outcomes as JSONL",
    )
    parser.add_argument(
        "--export-tsv",
        type=Path,
        default=None,
        metavar="PATH",
        help="write batch outcomes as TSV",
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    phrase_boost = not args.no_phrase_boost

    passages = ingest_corpus(args.corpus)
    catalog = load_catalog(args.catalog)
    queries_path = args.queries
    want_html = args.html or args.batch
    if args.batch or (args.html and args.query is None and not args.golden):
        rows = load_queries(queries_path)
        outcomes, summary = run_batch(
            rows,
            passages,
            catalog,
            top_k=args.top_k,
            min_confidence=args.min_confidence,
            phrase_boost=phrase_boost,
        )
        if args.export_jsonl is not None:
            from document_retrieval_ops.export_batch import write_batch_jsonl

            write_batch_jsonl(rows, outcomes, args.export_jsonl)
        if args.export_tsv is not None:
            from document_retrieval_ops.export_batch import write_batch_tsv

            write_batch_tsv(rows, outcomes, args.export_tsv)
        if want_html:
            from document_retrieval_ops.report import write_batch_report

            write_batch_report(
                rows, outcomes, summary, corpus_stats=summarize_corpus(passages)
            )
        if args.batch:
            if not args.counts:
                for query, outcome in outcomes:
                    print(f"query\t{query}")
                    if isinstance(outcome, Miss):
                        print(format_miss(outcome))
                        continue
                    for hit in outcome:
                        print(format_hit(hit, query))
                        if args.explain:
                            for line in explain_hit(
                                query,
                                hit,
                                passages,
                                catalog,
                                phrase_boost=phrase_boost,
                            ):
                                print(line)
            print(format_summary(summary))
            return 0 if summary.misses == 0 else 1
        if args.html and not args.batch:
            print(format_summary(summary))
            return 0 if summary.misses == 0 else 1

    query = args.query
    if args.golden or query is None:
        golden = next(q for q in load_queries(queries_path) if q.get("golden"))
        query = str(golden["query"])

    hits = retrieve(
        query,
        passages,
        top_k=args.top_k,
        window=args.window,
        record_type=args.record_type,
        date_from=args.date_from,
        date_to=args.date_to,
        catalog=catalog,
        min_confidence=args.min_confidence,
        phrase_boost=phrase_boost,
    )
    if not args.counts:
        print(f"query\t{query}")
    if not hits:
        reason = miss_reason(
            query,
            passages,
            catalog,
            window=args.window,
            record_type=args.record_type,
            date_from=args.date_from,
            date_to=args.date_to,
            min_confidence=args.min_confidence,
            phrase_boost=phrase_boost,
        )
        if args.counts:
            print("hits\t0")
        else:
            print(format_miss(Miss("ad-hoc", query, reason or "no term hit")))
        if args.html:
            from document_retrieval_ops.report import write_batch_report

            miss = Miss("ad-hoc", query, reason or "no term hit")
            write_batch_report(
                [{"id": "ad-hoc", "query": query}],
                [(query, miss)],
                BatchSummary(
                    queries=1,
                    hits=0,
                    misses=1,
                    mean_confidence=0.0,
                    weakest_id=None,
                ),
                corpus_stats=summarize_corpus(passages),
            )
        return 1
    if args.counts:
        print(f"hits\t{len(hits)}")
        return 0
    for hit in hits:
        print(format_hit(hit, query))
        if args.explain:
            for line in explain_hit(
                query,
                hit,
                passages,
                catalog,
                record_type=args.record_type,
                date_from=args.date_from,
                date_to=args.date_to,
                phrase_boost=phrase_boost,
            ):
                print(line)
    if args.html:
        from document_retrieval_ops.report import write_batch_report

        row = {"id": "ad-hoc", "query": query}
        write_batch_report(
            [row],
            [(query, hits)],
            BatchSummary(
                queries=1,
                hits=1,
                misses=0,
                mean_confidence=hits[0].confidence,
                weakest_id="ad-hoc",
            ),
            corpus_stats=summarize_corpus(passages),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
