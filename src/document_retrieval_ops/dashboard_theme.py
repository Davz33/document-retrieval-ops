"""Desk theme CSS loaded from disk beside this module."""

from __future__ import annotations

from pathlib import Path

_CSS_PATH = Path(__file__).with_name("dashboard_theme.css")
_WORKBENCH_PATH = Path(__file__).with_name("workbench_theme.css")
DASHBOARD_CSS = _CSS_PATH.read_text(encoding="utf-8")
WORKBENCH_CSS = _WORKBENCH_PATH.read_text(encoding="utf-8")
