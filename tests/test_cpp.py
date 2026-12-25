from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "cpp" / "src" / "main.cpp"
BINARY = ROOT / "cpp" / "build" / "retrieve_loop"
GOLDEN = "how long are signed contracts kept"


def _compiler() -> str | None:
    return shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")


def _python(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "document_retrieval_ops", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def cpp_bin() -> Path:
    compiler = _compiler()
    if compiler is None:
        pytest.skip("no C++ compiler")
    BINARY.parent.mkdir(parents=True, exist_ok=True)
    built = subprocess.run(
        [compiler, "-O2", "-std=c++17", "-o", str(BINARY), str(SRC)],
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stderr
    return BINARY


def test_cpp_golden_matches_python(cpp_bin: Path) -> None:
    py = _python([GOLDEN])
    cpp = subprocess.run(
        [str(cpp_bin), GOLDEN],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert py.returncode == 0
    assert cpp.returncode == 0
    assert cpp.stdout == py.stdout
    assert "doc-retention-policy" in cpp.stdout
    assert "confidence=0.75" in cpp.stdout


def test_cpp_window_matches_python(cpp_bin: Path) -> None:
    py = _python(["--window", "8", "signed contracts kept"])
    cpp = subprocess.run(
        [str(cpp_bin), "--window", "8", "signed contracts kept"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cpp.returncode == py.returncode
    assert cpp.stdout == py.stdout


def test_cpp_min_confidence_matches_python(cpp_bin: Path) -> None:
    py = _python(["--min-confidence", "0.76", GOLDEN])
    cpp = subprocess.run(
        [str(cpp_bin), "--min-confidence", "0.76", GOLDEN],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cpp.returncode == py.returncode == 1
    assert cpp.stdout == py.stdout
    assert "low confidence" in cpp.stdout


def test_cpp_batch_matches_python(cpp_bin: Path) -> None:
    py = _python(["--batch"])
    cpp = subprocess.run(
        [str(cpp_bin), "--batch"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cpp.returncode == py.returncode
    assert cpp.stdout == py.stdout
    assert "summary\tqueries=5\thits=2\tmisses=3" in cpp.stdout
    assert "weakest=q-reading-room" in cpp.stdout
    assert "**Signed**" in cpp.stdout
