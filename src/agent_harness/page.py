"""A shop page as the agent sees it: visible text, struck-through text, and schema.org offers.

Hidden elements (display:none, the `hidden` attribute, aria-hidden, common hidden classes) and
scripts are dropped from the text the model reads and from the text the guards check quotes
against. A sentence a shop hides from people therefore cannot become evidence.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"script", "style", "template", "noscript", "svg", "head"}
BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer",
         "table", "ul", "ol", "br", "dt", "dd", "nav", "main"}
HIDDEN_CLASSES = {"hidden", "d-none", "sr-only", "visually-hidden", "is-hidden"}
STRUCK_TAGS = {"del", "s", "strike"}
STRUCK_CLASS = re.compile(r"(^|[-_ ])(old|was|regular|compare|strike|mrp)([-_ ]|$)", re.IGNORECASE)


@dataclass
class Page:
    text: str
    struck_text: str
    unstruck_text: str
    jsonld_offers: list[dict] = field(default_factory=list)
    hidden_chars: int = 0
    headings: list[str] = field(default_factory=list)       # the visible h1 texts, each once
    jsonld_names: list[str] = field(default_factory=list)   # schema.org Product names, each once


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []  # (tag, hidden, struck)
        self.parts: list[tuple[str, bool]] = []         # (text, struck)
        self.hidden_chars = 0
        self.jsonld: list[str] = []
        self._in_jsonld = False
        self.headings: list[list[str]] = []

    def _flags(self) -> tuple[bool, bool, bool]:
        hidden = any(h for _, h, _ in self.stack)
        struck = any(s for _, _, s in self.stack)
        skip = any(t in SKIP for t, _, _ in self.stack)
        return hidden, struck, skip

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
        if tag in BLOCK:
            self.parts.append(("\n", False))
        if tag == "h1":
            self.headings.append([])
        if tag in VOID:
            return
        style = a.get("style", "").replace(" ", "").lower()
        classes = set(a.get("class", "").split())
        hidden = ("hidden" in a or a.get("aria-hidden") == "true" or "display:none" in style
                  or "visibility:hidden" in style or bool(classes & HIDDEN_CLASSES))
        struck = tag in STRUCK_TAGS or any(STRUCK_CLASS.search(c) for c in classes) or "line-through" in style
        self.stack.append((tag, hidden, struck))

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_jsonld = False
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag in BLOCK:
            self.parts.append(("\n", False))

    def handle_data(self, data):
        if self._in_jsonld:
            self.jsonld.append(data)
            return
        hidden, struck, skip = self._flags()
        if skip:
            return
        if hidden:
            self.hidden_chars += len(data.strip())
            return
        self.parts.append((data, struck))
        if self.headings and any(t == "h1" for t, _, _ in self.stack):
            self.headings[-1].append(data)


def _clean(s: str) -> str:
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in s.split("\n")]
    return "\n".join(line for line in lines if line)


def _once(texts) -> list[str]:
    return [t for t in dict.fromkeys(re.sub(r"\s+", " ", t).strip() for t in texts) if t]


def _products(blob: str) -> list[dict]:
    """The schema.org Products in one ld+json block. Shops write anything there: other shapes are skipped."""
    try:
        data = json.loads(blob)
    except (ValueError, RecursionError):
        return []
    items = data.get("@graph", data) if isinstance(data, dict) else data
    return [i for i in (items if isinstance(items, list) else [items]) if isinstance(i, dict) and i.get("@type") == "Product"]


def read_page(html: str) -> Page:
    r = _Reader()
    r.feed(html)
    r.close()
    text = _clean(" ".join(t for t, _ in r.parts))
    struck = _clean(" ".join(t for t, s in r.parts if s))
    unstruck = _clean(" ".join(t for t, s in r.parts if not s))
    offers: list[dict] = []
    products = [p for blob in r.jsonld for p in _products(blob)]
    for item in products:
        raw = item.get("offers") or []
        raw = raw if isinstance(raw, list) else [raw]
        if len(raw) == 1 and isinstance(raw[0], dict) and isinstance(raw[0].get("offers"), list):
            raw = raw[0]["offers"]  # AggregateOffer
        for o in raw:
            if isinstance(o, dict):
                offers.append({"name": o.get("name"), "price": o.get("price"), "currency": o.get("priceCurrency"),
                               "availability": str(o.get("availability", "")).rsplit("/", 1)[-1]})
    return Page(text=text, struck_text=struck, unstruck_text=unstruck, jsonld_offers=offers, hidden_chars=r.hidden_chars,
                headings=_once(" ".join(h) for h in r.headings),
                jsonld_names=_once(p["name"] for p in products if isinstance(p.get("name"), str)))
