from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from document_retrieval_ops.bench import main as bench_main
from document_retrieval_ops.loop import main as loop_main

ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args and args[0] == "bench":
        return bench_main(args[1:])
    if args and args[0] == "app":
        port = "8001"
        if len(args) >= 3 and args[1] == "--port":
            port = args[2]
        app = ROOT / "app" / "app.py"
        return subprocess.call(
            [sys.executable, "-m", "shiny", "run", str(app), "--port", port]
        )
    return loop_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
