"""Trim a passage to the words around the tightest query-term span."""

from __future__ import annotations

import re

from document_retrieval_ops.tokens import tokenize

WORD_RE = re.compile(r"[A-Za-z0-9]+")
ELLIPSIS = "\u2026"


def _tightest_word_span(
    positions: dict[str, list[int]], terms: list[str]
) -> tuple[int, int] | None:
    needed: list[str] = []
    seen: set[str] = set()
    for term in terms:
        if term not in seen and positions.get(term):
            seen.add(term)
            needed.append(term)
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


def excerpt(snippet: str, query: str, context: int = 10) -> str:
    """Keep the tightest query span plus `context` words on each side."""
    text = " ".join(snippet.split())
    if context < 0 or not text:
        return text
    matches = list(WORD_RE.finditer(text))
    if not matches:
        return text
    words = [m.group(0).lower() for m in matches]
    positions: dict[str, list[int]] = {}
    for index, word in enumerate(words):
        positions.setdefault(word, []).append(index)
    span = _tightest_word_span(positions, tokenize(query))
    if span is None:
        return text
    first = max(span[0] - context, 0)
    last = min(span[1] + context, len(matches) - 1)
    begin = matches[first].start()
    finish = matches[last].end() if last < len(matches) - 1 else len(text)
    out = text[begin:finish].strip()
    if first > 0:
        out = ELLIPSIS + " " + out
    if last < len(matches) - 1:
        out = out + " " + ELLIPSIS
    return out
