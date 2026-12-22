"""HTML -> readable text with the standard library only. Scripts, styles and hidden/template content are dropped and never
executed; block elements become line breaks and table rows become ``cell | cell`` lines so an order-confirmation page
or a saved e-mail keeps its structure (labels stay next to their values)."""
from __future__ import annotations

import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "noscript", "template", "head", "svg", "iframe", "object", "embed"}
_BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header",
          "footer", "blockquote", "pre", "hr", "table", "tbody", "thead", "tfoot", "form", "address", "dt", "dd"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0
        self._title: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag == "tr":
            self.out.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK or tag == "tr":
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK or tag == "tr":
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self._title.append(data)
        if not self._skip:
            self.out.append(data)


def html_to_text(raw: str) -> str:
    p = _Text()
    p.feed(raw)
    p.close()
    text = "".join(p.out)
    text = re.sub(r"[ \t\r\f\v\u00a0]+", " ", text)
    text = re.sub(r"^ \| ", "", text, flags=re.M)          # a leading cell separator is noise
    text = re.sub(r" ?\| ?(?=\n|$)", "", text, flags=re.M)  # so is a trailing one
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
