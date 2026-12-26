"""Facet counts over matched hits or the whole catalog."""

from __future__ import annotations

from typing import Iterable, Protocol


class _Cited(Protocol):
    doc_id: str


def _sorted_counts(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def facet_counts(
    hits: Iterable[_Cited],
    catalog: dict[str, dict[str, str]],
) -> dict[str, list[tuple[str, int]]]:
    types: dict[str, int] = {}
    years: dict[str, int] = {}
    for hit in hits:
        meta = catalog.get(hit.doc_id, {})
        kind = meta.get("record_type") or "unknown"
        date = meta.get("date") or ""
        year = date[:4] if date else "unknown"
        types[kind] = types.get(kind, 0) + 1
        years[year] = years.get(year, 0) + 1
    return {"record_type": _sorted_counts(types), "year": _sorted_counts(years)}


def catalog_facet_counts(
    catalog: dict[str, dict[str, str]],
) -> dict[str, list[tuple[str, int]]]:
    types: dict[str, int] = {}
    years: dict[str, int] = {}
    for meta in catalog.values():
        kind = meta.get("record_type") or "unknown"
        date = meta.get("date") or ""
        year = date[:4] if date else "unknown"
        types[kind] = types.get(kind, 0) + 1
        years[year] = years.get(year, 0) + 1
    return {"record_type": _sorted_counts(types), "year": _sorted_counts(years)}


def format_facet_lines(facets: dict[str, list[tuple[str, int]]]) -> list[str]:
    lines: list[str] = []
    for name in ("record_type", "year"):
        for value, count in facets.get(name, []):
            lines.append(f"facet\t{name}\t{value}\t{count}")
    return lines
