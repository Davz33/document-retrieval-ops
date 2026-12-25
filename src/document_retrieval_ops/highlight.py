"""Mark query terms in a snippet for the terminal or for HTML."""

from __future__ import annotations

import html
import re

WORD_RE = re.compile(r"[A-Za-z0-9]+")


def highlight_terminal(text: str, terms: set[str]) -> str:
    if not terms:
        return text

    def repl(match: re.Match[str]) -> str:
        word = match.group(0)
        if word.lower() in terms:
            return f"**{word}**"
        return word

    return WORD_RE.sub(repl, text)


def highlight_html(text: str, terms: set[str]) -> str:
    escaped = html.escape(text, quote=True)
    if not terms:
        return escaped

    def repl(match: re.Match[str]) -> str:
        word = match.group(0)
        if word.lower() in terms:
            return f"<mark>{word}</mark>"
        return word

    return WORD_RE.sub(repl, escaped)
