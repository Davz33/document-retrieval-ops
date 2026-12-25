"""Time Python, C++, and Rattle on the same fictional corpus."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "fixtures" / "bench" / "data"
CPP_SRC = ROOT / "cpp" / "src" / "main.cpp"
CPP_BIN = ROOT / "cpp" / "build" / "retrieve_loop"
RATTLE_SRC = ROOT / "rattle" / "retrieve_loop" / "src" / "main.rs"
RATTLE_BIN = ROOT / "rattle" / "retrieve_loop" / "retrieve_loop"

DEFAULT_DOCS = 240
DEFAULT_QUERIES = 80

TYPES = ("policy", "notice", "checklist", "guide", "ledger")
TOPICS = (
    ("signed", "contracts", "kept", "seven", "years"),
    ("reading", "room", "open", "tuesday", "friday"),
    ("hold", "cover", "sheet", "release", "clerk"),
    ("intake", "shelf", "mark", "date", "stamp"),
    ("citation", "document", "passage", "snippet", "clerk"),
    ("drafts", "twelve", "months", "shredded", "closed"),
    ("offsite", "crate", "stack", "minutes", "board"),
    ("visitor", "desk", "book", "pencil", "locker"),
)


def write_dataset(
    folder: Path, n_docs: int, n_queries: int, *, keep_corpus: bool = False
) -> dict[str, int]:
    corpus = folder / "corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    documents: list[dict[str, str]] = []
    if keep_corpus and any(corpus.glob("*.txt")):
        catalog_path = folder / "catalog.json"
        if catalog_path.is_file():
            documents = json.loads(catalog_path.read_text(encoding="utf-8"))["documents"]
        else:
            documents = [
                {"doc_id": path.stem, "record_type": "document", "date": "2020-01-01"}
                for path in sorted(corpus.glob("*.txt"))
            ]
        n_docs = len(documents)
    for i in range(n_docs if not keep_corpus or not any(corpus.glob("*.txt")) else 0):
        doc_id = f"doc-bench-{i:04d}"
        record_type = TYPES[i % len(TYPES)]
        year = 2018 + (i % 7)
        month = 1 + (i % 12)
        day = 1 + (i % 27)
        date = f"{year:04d}-{month:02d}-{day:02d}"
        topic = TOPICS[i % len(TOPICS)]
        title = (
            f"Lindenhof Records Office — bench file {i:04d}\n"
            f"Document id: {doc_id}"
        )
        body = (
            f"The {topic[0]} {topic[1]} {topic[2]} note sits with the "
            f"{topic[3]} {topic[4]} slip for this fictional box."
        )
        extra = (
            f"A clerk copies the cover list before the box leaves the counter. "
            f"File {i:04d} stays in the closed stack until the date on the card."
        )
        (corpus / f"{doc_id}.txt").write_text(
            f"{title}\n\n{body}\n\n{extra}\n", encoding="utf-8"
        )
        documents.append({"doc_id": doc_id, "record_type": record_type, "date": date})
    (folder / "catalog.json").write_text(
        json.dumps({"documents": documents}, indent=2) + "\n", encoding="utf-8"
    )
    queries: list[dict[str, object]] = []
    for i in range(n_queries):
        topic = TOPICS[i % len(TOPICS)]
        queries.append(
            {
                "id": f"q-bench-{i:03d}",
                "query": f"{topic[0]} {topic[1]} {topic[2]}",
                "golden": i == 0,
            }
        )
    (folder / "queries.json").write_text(
        json.dumps({"queries": queries}, indent=2) + "\n", encoding="utf-8"
    )
    return {"docs": n_docs, "queries": n_queries, "passages": n_docs * 3}


def _compile_cpp() -> Path | None:
    compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
    if compiler is None or not CPP_SRC.is_file():
        return None
    CPP_BIN.parent.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [compiler, "-O2", "-std=c++17", "-o", str(CPP_BIN), str(CPP_SRC)],
        capture_output=True,
        text=True,
    )
    if built.returncode != 0:
        raise RuntimeError(built.stderr or "C++ compile failed")
    return CPP_BIN


def _compile_rattle_host() -> Path | None:
    rustc = shutil.which("rustc")
    if rustc is None or not RATTLE_SRC.is_file():
        return None
    RATTLE_BIN.parent.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [rustc, "-C", "opt-level=3", "-o", str(RATTLE_BIN), str(RATTLE_SRC)],
        capture_output=True,
        text=True,
    )
    if built.returncode != 0:
        raise RuntimeError(built.stderr or "rustc of Rattle dialect failed")
    return RATTLE_BIN


def _engine_args(folder: Path) -> list[str]:
    return [
        "--batch",
        "--counts",
        "--corpus",
        str(folder / "corpus"),
        "--catalog",
        str(folder / "catalog.json"),
        "--queries",
        str(folder / "queries.json"),
    ]


def _time_command(cmd: list[str], repeats: int) -> tuple[float, str]:
    started = time.perf_counter()
    stdout = ""
    for _ in range(repeats):
        proc = subprocess.run(
            cmd, cwd=ROOT, capture_output=True, check=False, timeout=180
        )
        stdout = proc.stdout.decode("utf-8", errors="replace")
        if proc.returncode not in (0, 1):
            err = proc.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(err or f"command failed: {cmd}")
        if "summary\t" not in stdout:
            raise RuntimeError(f"missing summary from {cmd}")
    elapsed = time.perf_counter() - started
    return elapsed / repeats, stdout


def run_bench(
    n_docs: int = DEFAULT_DOCS,
    n_queries: int = DEFAULT_QUERIES,
    repeats: int = 3,
) -> dict[str, Any]:
    keep = (DATA_DIR / "corpus").is_dir() and len(list((DATA_DIR / "corpus").glob("*.txt"))) >= 100
    expected = write_dataset(DATA_DIR, n_docs, n_queries, keep_corpus=keep)
    if keep:
        n_docs = expected["docs"]
    flags = _engine_args(DATA_DIR)
    py_seconds, py_out = _time_command(
        [sys.executable, "-m", "document_retrieval_ops", *flags], repeats
    )
    runs: list[dict[str, Any]] = [
        {"engine": "python", "seconds": py_seconds, "summary": py_out.strip()}
    ]
    cpp = _compile_cpp()
    if cpp is not None:
        sec, stdout = _time_command([str(cpp), *flags], repeats)
        runs.append({"engine": "c++", "seconds": sec, "summary": stdout.strip()})
    native = _compile_rattle_host()
    if native is not None:
        sec, stdout = _time_command([str(native), *flags], repeats)
        runs.append(
            {
                "engine": "rattle (rustc of dialect source)",
                "seconds": sec,
                "summary": stdout.strip(),
            }
        )
    faster = min(runs, key=lambda run: float(run["seconds"]))
    return {
        "docs": n_docs,
        "queries": n_queries,
        "repeats": repeats,
        "dataset": str(DATA_DIR),
        "expected": expected,
        "runs": runs,
        "faster": faster["engine"],
        "note": (
            "Same corpus and queries for every engine (public Federal Register slice when present). "
            "Rattle's compiler targets x86-64 Linux; on this laptop the "
            "host Rattle row is rustc of the dialect source."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="document_retrieval_ops bench")
    parser.add_argument("--docs", type=int, default=DEFAULT_DOCS)
    parser.add_argument("--queries", type=int, default=DEFAULT_QUERIES)
    parser.add_argument("--repeats", type=int, default=3)
    parsed = parser.parse_args(argv if argv is not None else sys.argv[1:])
    report = run_bench(
        n_docs=parsed.docs, n_queries=parsed.queries, repeats=parsed.repeats
    )
    out = ROOT / ".demo-output"
    out.mkdir(exist_ok=True)
    (out / "bench.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"docs={report['docs']} queries={report['queries']} repeats={report['repeats']}")
    for run in report["runs"]:
        ms = float(run["seconds"]) * 1000
        print(f"{run['engine']}: {ms:.1f} ms  {run['summary']}")
    print(f"faster: {report['faster']}")
    print(f"wrote {out / 'bench.json'}")
    return 0
