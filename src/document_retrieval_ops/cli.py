"""Command line entry point for the retrieval loop."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from document_retrieval_ops.excerpt import excerpt
from document_retrieval_ops.facets import facet_counts, format_facet_lines
from document_retrieval_ops.highlight import highlight_terminal
from document_retrieval_ops.loop import (
    BatchSummary,
    Hit,
    Miss,
    collection_stats,
    explain_hit,
    format_miss,
    format_summary,
    ingest_corpus,
    load_catalog,
    load_queries,
    miss_reason,
    retrieve,
    summarize_corpus,
    tokenize,
)
from document_retrieval_ops.suggest import format_suggest_lines, suggest_terms


def _vocab_df(passages) -> dict[str, int]:
    _n, _avgdl, df = collection_stats(passages)
    return df


def format_hit(hit: Hit, query: str = "", context: int | None = None) -> str:
    snippet = " ".join(hit.snippet.split())
    if context is not None:
        snippet = excerpt(snippet, query, context)
    if query:
        snippet = highlight_terminal(snippet, set(tokenize(query)))
    return (
        f"{hit.citation}\tscore={hit.score:.4f}\t"
        f"confidence={hit.confidence:.2f}\t{snippet}"
    )


def page_slice(
    hits: list[Hit], page: int | None, page_size: int | None, top_k: int
) -> tuple[list[Hit], str | None]:
    if page is None and page_size is None:
        return hits[:top_k], None
    size = page_size if page_size is not None else max(top_k, 1)
    size = max(size, 1)
    number = page if page is not None else 1
    number = max(number, 1)
    total = len(hits)
    pages = math.ceil(total / size) if total else 0
    start = (number - 1) * size
    shown = hits[start : start + size]
    line = f"page\t{number}/{pages}\tsize={size}\tshown={len(shown)}\ttotal={total}"
    return shown, line


def _extra_lines(
    query: str,
    hits: list[Hit],
    passages,
    catalog: dict[str, dict[str, str]],
    df: dict[str, int],
    *,
    show_suggest: bool,
    show_facets: bool,
) -> list[str]:
    lines: list[str] = []
    if show_suggest:
        lines.extend(format_suggest_lines(suggest_terms(query, df)))
    if show_facets:
        lines.extend(format_facet_lines(facet_counts(hits, catalog)))
    return lines


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="document_retrieval_ops",
        description="Retrieve cited snippets from the fictional corpus.",
    )
    parser.add_argument("query", nargs="*", help="query text")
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
    parser.add_argument("--suggest", action="store_true", help="print spelling and prefix suggestions for unknown terms")
    parser.add_argument("--facets", action="store_true", help="print record-type and year counts for matched hits")
    parser.add_argument(
        "--context",
        type=int,
        default=None,
        metavar="N",
        help="trim each printed snippet to N words around the tightest query span",
    )
    parser.add_argument("--page", type=int, default=None, metavar="N", help="1-based result page")
    parser.add_argument("--page-size", type=int, default=None, metavar="S", help="hits per page")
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
    parser.add_argument(
        "--export-csv",
        type=Path,
        default=None,
        metavar="PATH",
        help="write one CSV row per query and hit",
    )
    return parser


def _print_hits(
    query: str,
    hits: list[Hit],
    passages,
    catalog: dict[str, dict[str, str]],
    args: argparse.Namespace,
    phrase_boost: bool,
) -> None:
    for hit in hits:
        print(format_hit(hit, query, context=args.context))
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


def _run_batch(args: argparse.Namespace, phrase_boost: bool) -> int:
    passages = ingest_corpus(args.corpus)
    catalog = load_catalog(args.catalog)
    rows = load_queries(args.queries)
    df = _vocab_df(passages)
    outcomes: list[tuple[str, list[Hit] | Miss]] = []
    confidences: list[tuple[str, float]] = []
    misses = 0
    use_pages = args.page is not None or args.page_size is not None
    top_k = len(passages) or 1
    for row in rows:
        query = str(row["query"])
        hits = retrieve(
            query,
            passages,
            top_k=top_k,
            window=row.get("window"),  # type: ignore[arg-type]
            record_type=row.get("record_type"),  # type: ignore[arg-type]
            date_from=row.get("date_from"),  # type: ignore[arg-type]
            date_to=row.get("date_to"),  # type: ignore[arg-type]
            catalog=catalog,
            min_confidence=args.min_confidence,
            phrase_boost=phrase_boost,
        )
        if hits:
            outcomes.append((query, hits))
            confidences.append((str(row["id"]), hits[0].confidence))
            shown = hits[: args.top_k]
            page_line = None
            if use_pages:
                shown, page_line = page_slice(hits, args.page, args.page_size, args.top_k)
            if not args.counts:
                if page_line:
                    print(page_line)
                else:
                    print(f"query\t{query}")
                _print_hits(query, shown, passages, catalog, args, phrase_boost)
                for line in _extra_lines(
                    query,
                    hits,
                    passages,
                    catalog,
                    df,
                    show_suggest=args.suggest,
                    show_facets=args.facets,
                ):
                    print(line)
            continue
        misses += 1
        reason = miss_reason(
            query,
            passages,
            catalog,
            window=row.get("window"),  # type: ignore[arg-type]
            record_type=row.get("record_type"),  # type: ignore[arg-type]
            date_from=row.get("date_from"),  # type: ignore[arg-type]
            date_to=row.get("date_to"),  # type: ignore[arg-type]
            min_confidence=args.min_confidence,
            phrase_boost=phrase_boost,
        ) or "no term hit"
        outcomes.append((query, Miss(str(row["id"]), query, reason)))
        if not args.counts:
            if args.page is None and args.page_size is None:
                print(f"query\t{query}")
            print(format_miss(Miss(str(row["id"]), query, reason)))
            if args.suggest:
                for line in format_suggest_lines(suggest_terms(query, df)):
                    print(line)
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
    if args.export_jsonl is not None:
        from document_retrieval_ops.export_batch import write_batch_jsonl

        write_batch_jsonl(rows, outcomes, args.export_jsonl)
    if args.export_tsv is not None:
        from document_retrieval_ops.export_batch import write_batch_tsv

        write_batch_tsv(rows, outcomes, args.export_tsv)
    if args.export_csv is not None:
        from document_retrieval_ops.export_batch import write_batch_csv

        write_batch_csv(rows, outcomes, args.export_csv)
    if args.html or args.batch:
        from document_retrieval_ops.report import write_batch_report

        write_batch_report(rows, outcomes, summary, corpus_stats=summarize_corpus(passages))
    print(format_summary(summary))
    return 0 if misses == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    phrase_boost = not args.no_phrase_boost
    query = " ".join(args.query) if args.query else None
    if args.batch or (args.html and query is None and not args.golden):
        return _run_batch(args, phrase_boost)

    passages = ingest_corpus(args.corpus)
    catalog = load_catalog(args.catalog)
    queries_path = args.queries
    df = _vocab_df(passages)
    if args.golden or query is None:
        golden = next(q for q in load_queries(queries_path) if q.get("golden"))
        query = str(golden["query"])
    use_pages = args.page is not None or args.page_size is not None
    hits = retrieve(
        query,
        passages,
        top_k=(len(passages) or 1) if use_pages else args.top_k,
        window=args.window,
        record_type=args.record_type,
        date_from=args.date_from,
        date_to=args.date_to,
        catalog=catalog,
        min_confidence=args.min_confidence,
        phrase_boost=phrase_boost,
    )
    shown = hits
    page_line = None
    if use_pages:
        shown, page_line = page_slice(hits, args.page, args.page_size, args.top_k)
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
        ) or "no term hit"
        if args.counts:
            print("hits\t0")
        else:
            if page_line:
                print(page_line)
            else:
                print(f"query\t{query}")
            print(format_miss(Miss("ad-hoc", query, reason)))
            if args.suggest:
                for line in format_suggest_lines(suggest_terms(query, df)):
                    print(line)
        if args.html:
            from document_retrieval_ops.report import write_batch_report

            miss = Miss("ad-hoc", query, reason)
            write_batch_report(
                [{"id": "ad-hoc", "query": query}],
                [(query, miss)],
                BatchSummary(queries=1, hits=0, misses=1, mean_confidence=0.0, weakest_id=None),
                corpus_stats=summarize_corpus(passages),
            )
        return 1
    if args.counts:
        print(f"hits\t{len(shown)}")
        return 0
    if page_line:
        print(page_line)
    else:
        print(f"query\t{query}")
    _print_hits(query, shown, passages, catalog, args, phrase_boost)
    for line in _extra_lines(
        query,
        hits,
        passages,
        catalog,
        df,
        show_suggest=args.suggest,
        show_facets=args.facets,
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
    return 0 if shown else 1


if __name__ == "__main__":
    raise SystemExit(main())
