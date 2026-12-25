from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "rattle" / "retrieve_loop" / "src" / "main.rs"
BINARY = ROOT / "rattle" / "retrieve_loop" / "retrieve_loop"
GOLDEN = "how long are signed contracts kept"


def _python(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "document_retrieval_ops", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def rattle_bin() -> Path:
    rustc = shutil.which("rustc")
    if rustc is None:
        pytest.skip("no rustc for the Rattle dialect host build")
    BINARY.parent.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [rustc, "-C", "opt-level=3", "-o", str(BINARY), str(SRC)],
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stderr
    return BINARY


def test_rattle_golden_matches_python(rattle_bin: Path) -> None:
    py = _python([GOLDEN])
    host = subprocess.run(
        [str(rattle_bin), GOLDEN],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert py.returncode == 0
    assert host.returncode == 0
    assert host.stdout == py.stdout
    assert "doc-retention-policy" in host.stdout
    assert "confidence=0.75" in host.stdout


def test_rattle_window_matches_python(rattle_bin: Path) -> None:
    py = _python(["--window", "8", "signed contracts kept"])
    host = subprocess.run(
        [str(rattle_bin), "--window", "8", "signed contracts kept"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert host.returncode == py.returncode
    assert host.stdout == py.stdout


def test_rattle_min_confidence_matches_python(rattle_bin: Path) -> None:
    py = _python(["--min-confidence", "0.76", GOLDEN])
    host = subprocess.run(
        [str(rattle_bin), "--min-confidence", "0.76", GOLDEN],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert host.returncode == py.returncode == 1
    assert host.stdout == py.stdout
    assert "low confidence" in host.stdout


def test_rattle_batch_matches_python(rattle_bin: Path) -> None:
    py = _python(["--batch"])
    host = subprocess.run(
        [str(rattle_bin), "--batch"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert host.returncode == py.returncode
    assert host.stdout == py.stdout
    assert "summary\tqueries=5\thits=2\tmisses=3" in host.stdout
    assert "weakest=q-reading-room" in host.stdout
    assert "**Signed**" in host.stdout
