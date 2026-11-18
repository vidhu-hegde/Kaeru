"""Turning a pasted or forwarded email into plain text, and finding quotes in it.

The LLM reads the plain text and quotes it; code then checks every quote against the same plain
text. So both sides see exactly the same characters.
"""

from __future__ import annotations

import html
import re
import unicodedata
from html.parser import HTMLParser

_BLOCK_TAGS = {
    "br",
    "p",
    "div",
    "tr",
    "li",
    "table",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}
_CELL_TAGS = {"td", "th"}
_SKIP_TAGS = {"script", "style", "head"}
_LOOKS_LIKE_HTML = re.compile(r"<\s*(html|body|table|div|p|br|td)\b", re.IGNORECASE)


class _TextOnly(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skipping += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in _CELL_TAGS:
            self.parts.append("  ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skipping:
            self._skipping -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def email_to_text(raw: str) -> str:
    """Plain text of the email. HTML is turned into text (tags dropped, entities decoded);
    plain text keeps its spacing, so columns (e.g. a PDF receipt) stay lined up for the LLM."""
    is_html = bool(_LOOKS_LIKE_HTML.search(raw))
    text = raw
    if is_html:
        parser = _TextOnly()
        parser.feed(raw)
        parser.close()
        text = html.unescape("".join(parser.parts))
    text = (
        unicodedata.normalize("NFKC", text).replace("\xa0", " ").replace("\t", "    ")
    )
    lines = [
        re.sub(r" +", " ", line).strip() if is_html else line.rstrip()
        for line in text.splitlines()
    ]
    out: list[str] = []
    for line in lines:  # at most one empty line in a row
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def squash(text: str) -> str:
    """Every run of spaces and line breaks becomes one space. Case is kept."""
    return re.sub(r"\s+", " ", text).strip()


def found_in(quote: str, text: str) -> bool:
    """True when the quote is copied from the text (line breaks and extra spaces aside).
    Case must match: the quote is shown to the user as the email's own words."""
    q = squash(quote)
    return bool(q) and q in squash(text)
