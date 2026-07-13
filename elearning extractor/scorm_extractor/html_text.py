from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any


class HtmlToText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.list_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"p", "div", "section", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._newline()
        elif tag == "br":
            self._newline()
        elif tag in {"li", "dt"}:
            self._newline()
            self.parts.append("- ")
        elif tag in {"ul", "ol"}:
            self.list_depth += 1
            self._newline()

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "section", "tr", "li", "dt", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._newline()
        elif tag in {"ul", "ol"}:
            self.list_depth = max(0, self.list_depth - 1)
            self._newline()

    def handle_data(self, data: str) -> None:
        text = re.sub(r"\s+", " ", data)
        if text.strip():
            self.parts.append(text)

    def _newline(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def text(self) -> str:
        text = "".join(self.parts)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def html_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float, bool)):
        return str(value)
    text = str(value)
    if "<" in text and ">" in text:
        parser = HtmlToText()
        parser.feed(text)
        return parser.text()
    return re.sub(r"\s+", " ", text).strip()

