from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

# pytest adds src via pythonpath, but child processes do not inherit that.
_parts = [str(SRC)]
if existing := os.environ.get("PYTHONPATH"):
    _parts.append(existing)
os.environ["PYTHONPATH"] = os.pathsep.join(_parts)
