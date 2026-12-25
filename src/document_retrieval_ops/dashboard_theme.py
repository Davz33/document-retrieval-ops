"""Library catalog desk theme (CSS on disk)."""

from __future__ import annotations

from pathlib import Path

_CSS_PATH = Path(__file__).with_name("dashboard_theme.css")
DASHBOARD_CSS = _CSS_PATH.read_text(encoding="utf-8")
