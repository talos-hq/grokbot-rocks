#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Scrape the public Grok Bot directory into data/directory.json.

The source page (https://readmultiplex.com/grokbot-rocks/) lays out each
category as an <h2> heading followed by a <div class="rmx-dir"> grid of
<div class="c"> cards:

    <div class="c">
      <a href="https://x.ai/bot/..."><b>Name</b></a>
      <span class="mk">by Author</span>
      <p>One-line description.</p>
    </div>

Only the public listings are on the page; the members-only section is not
scraped. Re-run this script to refresh the snapshot the site is built from.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, auto
from html.parser import HTMLParser
from pathlib import Path
from typing import TypedDict

SOURCE = "https://readmultiplex.com/grokbot-rocks/"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "directory.json"
USER_AGENT = "Mozilla/5.0 (compatible; grokbot-rocks-archiver/1.0)"
_CARD_CLASS = "c"
_AUTHOR_CLASS = "mk"

# Headings that sit between categories but are not categories themselves.
NOT_CATEGORIES = frozenset(
    {
        "every grok bot: the complete directory",
        "grok bot tips",
        "grok bot faq",
        "work with brian roemmele",
        "members-only: the grok bot insider guide",
        "support readmultiplex at multiplex.tips",
        "support readmultiplex",
        "members",
        "listen",
        "the multiplex",
        "free email",
    }
)

PSEUDO_CATEGORIES = frozenset(
    {
        "from brian roemmele",
        "the most popular grok bots right now",
    }
)


class CardField(Enum):
    """Typed field currently being buffered while parsing a directory card."""

    NAME = auto()
    AUTHOR = auto()
    DESCRIPTION = auto()


class _HtmlTag(Enum):
    """HTML tags relevant to directory parsing."""

    H2 = "h2"
    A = "a"
    B = "b"
    SPAN = "span"
    P = "p"

    @classmethod
    def parse(cls, raw: str) -> _HtmlTag | None:  # pyrighter: edge
        try:
            return cls(raw)
        except ValueError:
            return None


class _HtmlAttr(Enum):
    """HTML attribute names inspected by DirectoryParser."""

    CLASS = "class"
    HREF = "href"

    @classmethod
    def parse(cls, raw: str) -> _HtmlAttr | None:  # pyrighter: edge
        try:
            return cls(raw)
        except ValueError:
            return None


_FIELD_END_TAGS = frozenset({_HtmlTag.A, _HtmlTag.B, _HtmlTag.SPAN, _HtmlTag.P})


@dataclass(frozen=True, slots=True)
class _TagAttrs:
    """Typed projection of the HTML attributes inspected by DirectoryParser."""

    raw_class: str | None
    classes: tuple[str, ...]
    href: str | None

    @classmethod
    def parse_attrs(cls, attrs: Sequence[Sequence[str | None]]) -> _TagAttrs:
        raw_class: str | None = None
        href: str | None = None
        for pair in attrs:
            if len(pair) != 2:
                continue
            key, value = pair[0], pair[1]
            if key is None:
                continue
            attr = _HtmlAttr.parse(key)
            if attr is _HtmlAttr.CLASS:
                raw_class = value
            elif attr is _HtmlAttr.HREF:
                href = value
        classes = tuple((raw_class or "").split())
        return cls(raw_class=raw_class, classes=classes, href=href)


@dataclass(slots=True)
class _CardDraft:
    """Mutable accumulator for a single <div class="c"> card during parsing."""

    name: str | None = None
    url: str | None = None
    author: str = ""
    description: str = ""

    def set_if_empty(self, field: CardField, value: str) -> None:
        if not value:
            return
        if field is CardField.NAME and not self.name:
            self.name = value
        elif field is CardField.AUTHOR and not self.author:
            self.author = value
        elif field is CardField.DESCRIPTION and not self.description:
            self.description = value


class BotEntryJson(TypedDict):
    """Wire JSON schema for a single bot entry in data/directory.json."""

    name: str
    author: str
    url: str
    description: str
    category: str


class DirectoryPayload(TypedDict):
    """Wire JSON schema for data/directory.json."""

    generated: str
    source: str
    source_title: str
    upstream: str
    total: int
    categories: list[str]
    entries: list[BotEntryJson]


@dataclass(frozen=True, slots=True)
class _BotDedupKey:
    """Case-insensitive deduplication identity for a directory entry."""

    name: str
    author: str


@dataclass(frozen=True, slots=True)
class BotEntry:
    """A single scraped Grok Bot directory entry."""

    name: str
    author: str
    url: str
    description: str
    category: str

    def dedup_key(self) -> _BotDedupKey:
        return _BotDedupKey(name=self.name.lower(), author=self.author.lower())

    def to_json(self) -> BotEntryJson:
        return {
            "name": self.name,
            "author": self.author,
            "url": self.url,
            "description": self.description,
            "category": self.category,
        }


class DirectoryParser(HTMLParser):
    """Walk the page, collecting (category, name, author, url, description)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.heading: str | None = None
        self.entries: list[BotEntry] = []
        self._in_h2 = False
        self._h2_buf: list[str] = []
        self._card_depth = 0  # depth inside div.c
        self._field: CardField | None = None
        self._buf: list[str] = []
        self._card = _CardDraft()

    # -- heading -------------------------------------------------------
    def handle_starttag(self, tag: str, attrs: Sequence[Sequence[str | None]]) -> None:
        parsed_tag = _HtmlTag.parse(tag)
        tag_attrs = _TagAttrs.parse_attrs(attrs)
        if parsed_tag is _HtmlTag.H2:
            self._in_h2 = True
            self._h2_buf = []
        elif _CARD_CLASS in tag_attrs.classes and tag_attrs.raw_class == _CARD_CLASS:
            self._card_depth = 1
            self._card = _CardDraft()
        elif self._card_depth:
            self._card_depth += 1
            if parsed_tag is _HtmlTag.A and tag_attrs.href:
                self._card.url = tag_attrs.href
                self._field = CardField.NAME
                self._buf = []
            elif parsed_tag is _HtmlTag.B and self._card.name is None:
                self._field = CardField.NAME
                self._buf = []
            elif _AUTHOR_CLASS in tag_attrs.classes:
                self._field = CardField.AUTHOR
                self._buf = []
            elif parsed_tag is _HtmlTag.P:
                self._field = CardField.DESCRIPTION
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        parsed_tag = _HtmlTag.parse(tag)
        if parsed_tag is _HtmlTag.H2 and self._in_h2:
            self._in_h2 = False
            text = re.sub(r"\s+", " ", "".join(self._h2_buf)).strip()
            self.heading = text or self.heading
            return
        if self._card_depth:
            if self._field is not None:
                value = re.sub(r"\s+", " ", "".join(self._buf)).strip()
                self._card.set_if_empty(self._field, value)
                if parsed_tag in _FIELD_END_TAGS:
                    self._field = None
            self._card_depth -= 1
            if self._card_depth == 0:
                self._flush()

    def handle_data(self, data: str) -> None:
        if self._in_h2:
            self._h2_buf.append(data)
        elif self._card_depth and self._field is not None:
            self._buf.append(data)

    def _flush(self) -> None:
        card = self._card
        self._card = _CardDraft()
        if not card.name or not card.url:
            return
        category = self.heading or "Everything Else"
        category = re.sub(r"\s*Grok Bots?$", "", category).strip() or category
        if category.lower() in NOT_CATEGORIES:
            return
        author = card.author
        if author.lower().startswith("by "):
            author = author[3:].strip()
        self.entries.append(
            BotEntry(
                name=card.name,
                author=author,
                url=card.url,
                description=card.description,
                category=category,
            )
        )


def deduplicate_entries(raw_entries: list[BotEntry]) -> list[BotEntry]:
    """Deduplicate bots, letting real categories beat lead-in pseudo sections."""
    # Two lead-in sections ("From Brian Roemmele", "The Most Popular Grok
    # Bots Right Now") re-list bots that also appear under their real
    # category, usually with a different embed URL. Real categories win; the
    # lead-in copy is dropped when the bot is already filed elsewhere.
    filed = {
        entry.dedup_key()
        for entry in raw_entries
        if entry.category.lower() not in PSEUDO_CATEGORIES
    }

    seen: set[_BotDedupKey] = set()
    entries: list[BotEntry] = []
    for entry in raw_entries:
        key = entry.dedup_key()
        if key in seen:
            continue
        if entry.category.lower() in PSEUDO_CATEGORIES and key in filed:
            continue
        seen.add(key)
        entries.append(entry)

    entries.sort(key=lambda e: (e.category.lower(), e.name.lower()))
    return entries


def build_payload(
    entries: list[BotEntry],
    *,
    generated: str | None = None,
) -> DirectoryPayload:
    """Serialize deduplicated BotEntry records into the directory JSON payload."""
    categories = sorted({e.category for e in entries}, key=str.lower)
    timestamp = generated or datetime.now(UTC).replace(microsecond=0).isoformat()
    return {
        "generated": timestamp,
        "source": SOURCE,
        "source_title": "Every Grok Bot: The Complete Directory",
        "upstream": "@ReadMultiplex (Brian Roemmele)",
        "total": len(entries),
        "categories": categories,
        "entries": [e.to_json() for e in entries],
    }


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", errors="replace")


def main() -> int:
    html = fetch(SOURCE)
    parser = DirectoryParser()
    parser.feed(html)

    entries = deduplicate_entries(parser.entries)
    if len(entries) < 100:
        print(f"refusing to write: only {len(entries)} entries parsed", file=sys.stderr)
        return 1

    payload = build_payload(entries)
    categories = sorted({e.category for e in entries}, key=str.lower)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(entries)} bots in {len(categories)} categories")
    for category in categories:
        count = sum(1 for e in entries if e.category == category)
        print(f"  {count:5d}  {category}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
