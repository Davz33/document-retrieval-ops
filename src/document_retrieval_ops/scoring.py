"""BM25 helpers: phrase boost and per-term explain lines."""

from __future__ import annotations

import math
from dataclasses import dataclass

K1 = 1.2
B = 0.75
BIGRAM_BOOST = 0.35


def _unique_terms(terms: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for term in terms:
        if term in seen:
            continue
        seen.add(term)
        ordered.append(term)
    return ordered


def _bm25_idf(n_docs: int, df: int) -> float:
    return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))


def query_bigrams(query_terms: list[str]) -> list[tuple[str, str]]:
    if len(query_terms) < 2:
        return []
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for index in range(len(query_terms) - 1):
        pair = (query_terms[index], query_terms[index + 1])
        if pair in seen:
            continue
        seen.add(pair)
        pairs.append(pair)
    return pairs


def phrase_bigram_boost(query_terms: list[str], passage_tokens: list[str]) -> float:
    bigrams = query_bigrams(query_terms)
    if not bigrams or len(passage_tokens) < 2:
        return 0.0
    wanted = set(bigrams)
    matches = 0
    for index in range(len(passage_tokens) - 1):
        if (passage_tokens[index], passage_tokens[index + 1]) in wanted:
            matches += 1
    return BIGRAM_BOOST * matches


@dataclass(frozen=True)
class TermExplain:
    term: str
    idf: float
    tf: int
    contrib: float


def bm25_term_explains(
    query_terms: list[str],
    tokens: list[str],
    n_docs: int,
    avgdl: float,
    df: dict[str, int],
    k1: float = K1,
    b: float = B,
) -> list[TermExplain]:
    if not query_terms or not tokens or n_docs <= 0 or avgdl <= 0:
        return []
    counts: dict[str, int] = {}
    for tok in tokens:
        counts[tok] = counts.get(tok, 0) + 1
    dl = len(tokens)
    rows: list[TermExplain] = []
    for term in _unique_terms(query_terms):
        tf = counts.get(term, 0)
        if tf == 0:
            continue
        idf = _bm25_idf(n_docs, df.get(term, 0))
        denom = tf + k1 * (1.0 - b + b * dl / avgdl)
        contrib = idf * (tf * (k1 + 1.0)) / denom
        rows.append(TermExplain(term=term, idf=idf, tf=tf, contrib=contrib))
    rows.sort(key=lambda row: (-row.contrib, row.term))
    return rows


def format_explain_lines(rows: list[TermExplain]) -> list[str]:
    lines: list[str] = []
    for row in rows:
        lines.append(
            f"explain\t{row.term}\tidf={row.idf:.4f}\ttf={row.tf}\tcontrib={row.contrib:.4f}"
        )
    return lines