"""Did-you-mean suggestions: close spellings and prefixes over the vocabulary."""

from __future__ import annotations

from document_retrieval_ops.tokens import tokenize

MAX_PER_TERM = 2


def edit_distance(left: str, right: str, limit: int = 2) -> int:
    if left == right:
        return 0
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    prev = list(range(len(right) + 1))
    for i, lch in enumerate(left, start=1):
        cur = [i]
        row_min = i
        for j, rch in enumerate(right, start=1):
            cost = 0 if lch == rch else 1
            val = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur.append(val)
            row_min = min(row_min, val)
        if row_min > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def _candidates(term: str, df: dict[str, int]) -> list[tuple[tuple[int, int, int, str], str]]:
    max_dist = 1 if len(term) >= 3 else 0
    found: list[tuple[tuple[int, int, int, str], str]] = []
    for word, freq in df.items():
        if word == term:
            continue
        is_prefix = len(term) >= 3 and word.startswith(term)
        dist = edit_distance(term, word, max_dist)
        if not is_prefix and dist > max_dist:
            continue
        if dist > 2:
            continue
        key = (0 if is_prefix else 1, dist, -freq, word)
        found.append((key, word))
    found.sort(key=lambda item: item[0])
    return found[:MAX_PER_TERM]


def suggest_terms(query: str, df: dict[str, int]) -> list[tuple[str, list[str]]]:
    """Unknown query terms with up to two vocabulary neighbours each."""
    rows: list[tuple[str, list[str]]] = []
    for term in tokenize(query):
        if term in df:
            continue
        picks = [word for _key, word in _candidates(term, df)]
        if picks:
            rows.append((term, picks))
    return rows


def rewritten_queries(query: str, df: dict[str, int]) -> list[str]:
    """Swap the first neighbour into each unknown term and return clean rewrites."""
    rows = dict(suggest_terms(query, df))
    if not rows:
        return []
    max_choices = max(len(v) for v in rows.values())
    out: list[str] = []
    for slot in range(max_choices):
        words: list[str] = []
        for raw in query.split():
            clean = raw.lower().strip(".,;:!?()")
            picks = rows.get(clean)
            if picks:
                words.append(picks[min(slot, len(picks) - 1)])
            else:
                words.append(raw)
        candidate = " ".join(words)
        if candidate.lower() != query.lower() and candidate not in out:
            out.append(candidate)
    return out


def format_suggest_lines(rows: list[tuple[str, list[str]]]) -> list[str]:
    return [
        f"suggest\t{term}\t{'|'.join(picks)}"
        for term, picks in rows
    ]
