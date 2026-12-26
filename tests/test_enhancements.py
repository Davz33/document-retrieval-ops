"""Round 3: suggestions, facets, excerpts, paging, pins, CSV."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import pytest

from document_retrieval_ops.excerpt import excerpt
from document_retrieval_ops.facets import catalog_facet_counts, facet_counts, format_facet_lines
from document_retrieval_ops.loop import (
    collection_stats,
    ingest_corpus,
    load_catalog,
    load_queries,
    run_batch,
)
from document_retrieval_ops.export_batch import write_batch_csv
from document_retrieval_ops.report import render_report
from document_retrieval_ops.suggest import (
    edit_distance,
    format_suggest_lines,
    rewritten_queries,
    suggest_terms,
)
from document_retrieval_ops.workbench import (
    page_count,
    query_suggestions,
    rows_to_csv,
    search_facets,
    search_rows,
    search_total,
)
from document_retrieval_ops.workbench_panels import (
    excerpt_panel,
    facet_panel,
    pager_html,
    pinned_panel,
    suggestion_panel,
)

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = "how long are signed contracts kept"


def _cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "document_retrieval_ops", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _vocab() -> dict[str, int]:
    _n, _avg, df = collection_stats(ingest_corpus())
    return df


def test_edit_distance_basic() -> None:
    assert edit_distance("policys", "policy", 2) == 1
    assert edit_distance("zebra", "policy", 2) == 3
    assert edit_distance("same", "same", 1) == 0


def test_suggest_terms_finds_spelling_and_prefix() -> None:
    df = _vocab()
    rows = dict(suggest_terms("retention policys kept", df))
    assert "policy" in rows["policys"]
    assert "kept" not in rows
    prefix_rows = dict(suggest_terms("retent", df))
    assert "retention" in prefix_rows["retent"]


def test_suggest_ignores_known_terms() -> None:
    df = _vocab()
    assert suggest_terms("signed contracts kept", df) == []


def test_rewritten_queries_swaps_neighbour() -> None:
    rewrites = rewritten_queries("retention policys kept", _vocab())
    assert rewrites
    assert rewrites[0].startswith("retention policy")


def test_format_suggest_lines() -> None:
    lines = format_suggest_lines([("policys", ["policy", "policies"])])
    assert lines == ["suggest\tpolicys\tpolicy|policies"]


def test_facet_counts_over_hits_and_catalog() -> None:
    rows = search_facets(GOLDEN)
    assert rows["record_type"]
    assert sum(count for _, count in rows["record_type"]) == search_total(GOLDEN)
    catalog = catalog_facet_counts(load_catalog())
    assert dict(catalog["record_type"])["notice"] >= 200
    assert dict(catalog["year"])["2026"] >= 300
    lines = format_facet_lines(rows)
    assert any(line.startswith("facet\trecord_type\t") for line in lines)
    assert any(line.startswith("facet\tyear\t") for line in lines)


def test_facet_counts_on_missing_catalog_meta() -> None:
    from document_retrieval_ops.loop import Hit

    hit = Hit("ghost", 0, 1.0, "text")
    rows = facet_counts([hit], {})
    assert rows["record_type"] == [("unknown", 1)]
    assert rows["year"] == [("unknown", 1)]


def test_excerpt_trims_to_window_around_span() -> None:
    hit = next(
        row
        for row in search_rows(GOLDEN, top_k=5, context=None)
        if row["doc_id"] == "doc-retention-policy"
    )
    short = excerpt(hit["snippet"], "seven years", 4)
    assert "seven years" in short
    assert len(short.split()) < len(hit["snippet"].split())
    assert short.startswith("…") or short.startswith("After") or short.startswith("Signed")
    whole = excerpt(hit["snippet"], "seven years", 999)
    assert whole == " ".join(hit["snippet"].split())


def test_search_rows_with_context_and_paging() -> None:
    first = search_rows(GOLDEN, top_k=2, context=6, page=1, page_size=2)
    second = search_rows(GOLDEN, top_k=2, context=6, page=2, page_size=2)
    assert first and second
    assert first[0]["citation"] != second[0]["citation"]
    assert len(first[0]["snippet"]) <= 200
    assert page_count(10, 4) == 3
    assert page_count(0, 4) == 0


def test_cli_suggest_facets_context_page_flags() -> None:
    proc = _cli(["--suggest", "--facets", "--context", "6", "retention", "policys", "kept"])
    assert proc.returncode == 0
    assert "suggest\tpolicys\tpolicy" in proc.stdout
    assert "facet\trecord_type\t" in proc.stdout
    assert "…" in proc.stdout
    paged = _cli(["--page", "2", "--page-size", "2", GOLDEN])
    assert paged.returncode == 0
    first_line = paged.stdout.splitlines()[0]
    assert first_line.startswith("page\t2/")
    assert "shown=2" in first_line


def test_cli_miss_suggestions() -> None:
    proc = _cli(["--suggest", "zebra", "quilt"])
    assert proc.returncode == 1
    assert "missing\tad-hoc\tno term hit" in proc.stdout


def test_cli_batch_export_csv(tmp_path: Path) -> None:
    dest = tmp_path / "batch.csv"
    proc = _cli(["--batch", "--export-csv", str(dest), "--suggest"])
    assert proc.returncode == 1
    with dest.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert any(row["status"] == "hit" and row["rank"] == "1" for row in rows)
    assert any(row["status"] == "miss" and row["reason"] == "no term hit" for row in rows)
    assert any(row["query_id"] == "q-missing-terms" for row in rows)


def test_report_has_facet_strip_and_miss_suggestions() -> None:
    from document_retrieval_ops.loop import BatchSummary, Miss

    queries = load_queries()
    passages = ingest_corpus()
    outcomes, summary = run_batch(queries, passages, load_catalog())
    html = render_report(queries, outcomes, summary)
    assert "facet-strip" in html
    assert "Record types in the catalogue" in html
    assert 'class="card"' in html
    typo_rows = [{"id": "q-typo", "query": "retention policys kept"}]
    typo_miss = Miss("q-typo", "retention policys kept", "no term hit")
    typo_html = render_report(
        typo_rows,
        [("retention policys kept", typo_miss)],
        BatchSummary(queries=1, hits=0, misses=1, mean_confidence=0.0, weakest_id=None),
    )
    assert "Did you mean" in typo_html
    assert "policys" in typo_html
    assert "policy" in typo_html


def test_workbench_query_suggestions_and_panels() -> None:
    suggestions = query_suggestions("retention policys kept")
    assert suggestions["terms"]
    html = suggestion_panel(suggestions, "retention policys kept")
    assert "did you mean" in html
    assert "retention policy kept" in html
    facets = search_facets(GOLDEN)
    facet_html = facet_panel(facets, search_total(GOLDEN))
    assert "facet-chip" in facet_html
    rows = search_rows(GOLDEN, top_k=3, context=8)
    ex = excerpt_panel(rows, GOLDEN, {rows[0]["citation"]}, "page 1 of 1")
    assert "excerpt-row" in ex
    assert "<mark>" in ex
    assert "pinned" in ex
    pins = [{"citation": rows[0]["citation"], "query": GOLDEN, "snippet": rows[0]["snippet"]}]
    pin_html = pinned_panel(pins)
    assert "1 pinned" in pin_html
    assert rows[0]["citation"] in pin_html
    assert "pin-empty" in pinned_panel([])
    assert "Page <b>1</b> of 3" in pager_html(1, 3, 10, 4)


def test_workbench_csv_marks_pinned_rows() -> None:
    rows = search_rows(GOLDEN, top_k=2)
    marked = rows_to_csv(rows, pinned={rows[0]["citation"]})
    lines = marked.splitlines()
    assert lines[0].endswith(",pinned")
    assert lines[1].endswith(",yes")
    assert lines[2].endswith(",no")


@pytest.fixture(scope="module")
def cpp_bin() -> Path:
    import shutil

    binary = ROOT / "cpp" / "build" / "retrieve_loop"
    compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        pytest.skip("no C++ compiler")
    binary.parent.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [compiler, "-O2", "-std=c++17", "-o", str(binary), str(ROOT / "cpp" / "src" / "main.cpp")],
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stderr
    return binary


@pytest.fixture(scope="module")
def rattle_bin() -> Path:
    import shutil

    binary = ROOT / "rattle" / "retrieve_loop" / "retrieve_loop"
    rustc = shutil.which("rustc")
    if rustc is None:
        pytest.skip("no rustc")
    binary.parent.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [rustc, "-C", "opt-level=3", "-o", str(binary), str(ROOT / "rattle/retrieve_loop/src/main.rs")],
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stderr
    return binary


@pytest.mark.parametrize(
    "args",
    [
        ["--suggest", "--facets", "--context", "6", "retention", "policys", "kept"],
        ["--facets", "--page", "2", "--page-size", "2", GOLDEN],
        ["--suggest", "zebra", "quilt"],
        ["--context", "0", GOLDEN],
        ["--page", "9", "--page-size", "2", GOLDEN],
        ["--batch", "--suggest", "--facets"],
        ["--batch", "--page", "1", "--page-size", "2", "--context", "8"],
    ],
)
def test_engines_match_on_new_flags(cpp_bin: Path, rattle_bin: Path, args: list[str]) -> None:
    py = _cli(args)
    cpp = subprocess.run([str(cpp_bin), *args], cwd=ROOT, capture_output=True, text=True, check=False)
    rattle = subprocess.run(
        [str(rattle_bin), *args], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert cpp.returncode == py.returncode
    assert cpp.stdout == py.stdout
    assert rattle.returncode == py.returncode
    assert rattle.stdout == py.stdout
