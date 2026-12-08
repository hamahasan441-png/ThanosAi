"""HTML extraction. Script and style text are not kept."""

from __future__ import annotations

import hashlib
import json
from html.parser import HTMLParser


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.headings: list[str] = []
        self.links: list[str] = []
        self.canonical: str | None = None
        self.json_ld: list[object] = []
        self._skip = 0
        self._in_title = False
        self._heading: list[str] | None = None
        self._ld: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = {key: value for key, value in attrs}
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
            if tag == "script" and found.get("type") == "application/ld+json":
                self._ld = []
            return
        if tag == "title":
            self._in_title = True
        if tag in {"h1", "h2", "h3"}:
            self._heading = []
        if tag == "a" and found.get("href"):
            self.links.append(str(found["href"]))
        if tag == "link" and found.get("rel") == "canonical" and found.get("href"):
            self.canonical = str(found["href"])

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"}:
            if tag == "script" and self._ld is not None:
                raw = "".join(self._ld).strip()
                if raw:
                    try:
                        self.json_ld.append(json.loads(raw))
                    except json.JSONDecodeError:
                        self.json_ld.append({"invalid": True})
                self._ld = None
            self._skip = max(0, self._skip - 1)
        if tag == "title":
            self._in_title = False
        if tag in {"h1", "h2", "h3"} and self._heading is not None:
            heading = " ".join("".join(self._heading).split())
            if heading:
                self.headings.append(heading)
            self._heading = None

    def handle_data(self, data: str) -> None:
        if self._ld is not None:
            self._ld.append(data)
            return
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
        if self._heading is not None:
            self._heading.append(data)
        if data.strip():
            self.text_parts.append(data.strip())


def extract_html(markup: str) -> dict[str, object]:
    parser = _PageParser()
    parser.feed(markup)
    parser.close()
    title = " ".join("".join(parser.title_parts).split())
    text = "\n".join(parser.text_parts)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {
        "title": title,
        "text": text[:8000],
        "headings": parser.headings[:20],
        "links": parser.links[:30],
        "canonical": parser.canonical,
        "json_ld_count": len(parser.json_ld),
        "content_hash": digest,
        "kind": "html",
    }
