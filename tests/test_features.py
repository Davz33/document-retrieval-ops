from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from document_retrieval_ops.highlight import highlight_html, highlight_terminal
from document_retrieval_ops.loop import B, K1, format_hit, run_query, tokenize
from document_retrieval_ops.report import REPORT_PATH

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = "how long are signed contracts kept"


def test_bm25_defaults_match_lucene() -> None:
    assert K1 == 1.2
    assert B == 0.75


def test_bm25_still_ranks_retention_policy_first() -> None:
    hits = run_query(GOLDEN)
    assert hits[0].doc_id == "doc-retention-policy"
    assert hits[0].score > hits[1].score
    assert hits[0].confidence == 0.75


def test_bm25_prefers_the_hours_passage_over_the_title() -> None:
    hits = run_query("tuesday reading room open hours")
    assert hits[0].doc_id == "doc-reading-room"
    assert "Tuesday" in hits[0].snippet or "tuesday" in hits[0].snippet.lower()


def test_terminal_highlight_wraps_query_terms() -> None:
    text = "Signed contracts are kept for seven years."
    marked = highlight_terminal(text, set(tokenize(GOLDEN)))
    assert marked == "**Signed** **contracts** are **kept** for seven years."
    hit = run_query(GOLDEN)[0]
    line = format_hit(hit, GOLDEN)
    assert "**Signed**" in line
    assert "**contracts**" in line
    assert "**kept**" in line


def test_html_highlight_uses_mark() -> None:
    marked = highlight_html("Signed contracts are kept.", set(tokenize(GOLDEN)))
    assert marked == "<mark>Signed</mark> <mark>contracts</mark> are <mark>kept</mark>."


def test_phrase_boost_raises_golden_score() -> None:
    plain = run_query(GOLDEN, phrase_boost=False)
    boosted = run_query(GOLDEN, phrase_boost=True)
    assert plain[0].doc_id == boosted[0].doc_id
    assert boosted[0].score > plain[0].score


def test_explain_lists_bm25_terms() -> None:
    from document_retrieval_ops.loop import explain_hit, ingest_corpus, load_catalog

    hit = run_query(GOLDEN)[0]
    lines = explain_hit(GOLDEN, hit, ingest_corpus(), load_catalog())
    assert any(line.startswith("explain\tcontracts\t") for line in lines)
    assert any("phrase_boost" in line for line in lines)


def test_batch_export_jsonl_and_tsv(tmp_path: Path) -> None:
    from document_retrieval_ops.export_batch import write_batch_jsonl, write_batch_tsv
    from document_retrieval_ops.loop import ingest_corpus, load_catalog, load_queries, run_batch

    passages = ingest_corpus()
    catalog = load_catalog()
    rows = load_queries()
    outcomes, _summary = run_batch(rows, passages, catalog)
    jsonl = tmp_path / "out.jsonl"
    tsv = tmp_path / "out.tsv"
    write_batch_jsonl(rows, outcomes, jsonl)
    write_batch_tsv(rows, outcomes, tsv)
    assert '"status": "hit"' in jsonl.read_text(encoding="utf-8")
    assert "query_id\tquery\tstatus" in tsv.read_text(encoding="utf-8")


def test_batch_writes_html_report() -> None:
    if REPORT_PATH.exists():
        REPORT_PATH.unlink()
    proc = subprocess.run(
        [sys.executable, "-m", "document_retrieval_ops", "--batch"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    html = REPORT_PATH.read_text(encoding="utf-8")
    assert "Lindenhof Records Office" in html
    assert "<mark>Signed</mark>" in html
    assert "doc-retention-policy" in html
    assert "weakest query" in html
    assert "indexed terms" in html
    assert "q-contract-retention" in html
    assert "fonts.googleapis.com" in html
    assert "chart-card" in html
    assert ":root {{" not in html
    assert "--amber:" in html
    assert "--teal:" in html
    assert "--red:" in html


def test_min_confidence_keeps_golden_by_default() -> None:
    hits = run_query(GOLDEN)
    assert hits and hits[0].confidence == 0.75
    strict = run_query(GOLDEN, min_confidence=0.76)
    assert not strict


def test_min_confidence_miss_reason() -> None:
    from document_retrieval_ops.loop import ingest_corpus, load_catalog, miss_reason

    passages = ingest_corpus()
    catalog = load_catalog()
    assert miss_reason(GOLDEN, passages, catalog, min_confidence=0.76) == "low confidence"


def test_html_flag_writes_the_same_report() -> None:
    if REPORT_PATH.exists():
        REPORT_PATH.unlink()
    proc = subprocess.run(
        [sys.executable, "-m", "document_retrieval_ops", "--html"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert REPORT_PATH.is_file()
    assert "Lindenhof Records Office" in REPORT_PATH.read_text(encoding="utf-8")
