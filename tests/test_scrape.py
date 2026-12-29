"""Unit tests for scripts/scrape.py DirectoryParser and payload generation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from scrape import BotEntry, CardField, DirectoryParser, build_payload, deduplicate_entries

SAMPLE_HTML = """
<h2>From Brian Roemmele</h2>
<div class="rmx-dir">
  <div class="c">
    <a href="https://x.ai/bot/lead-in-copy"><b>Alfred</b></a>
    <span class="mk">by Robin Delta</span>
    <p>Lead-in duplicate should lose to real category.</p>
  </div>
  <div class="c">
    <a href="https://x.ai/bot/brian-only"><b>Only Lead-In</b></a>
    <span class="mk">by Brian</span>
    <p>Kept when not filed elsewhere.</p>
  </div>
</div>

<h2>Grok Bot FAQ</h2>
<div class="rmx-dir">
  <div class="c">
    <a href="https://x.ai/bot/ignored"><b>Ignored</b></a>
    <span class="mk">by Nobody</span>
    <p>Should be skipped because FAQ is not a category.</p>
  </div>
</div>

<h2>Coding &amp; Software Grok Bots</h2>
<div class="rmx-dir">
  <div class="c">
    <a href="https://x.ai/bot/real-alfred"><b>Alfred</b></a>
    <span class="mk">by Robin Delta</span>
    <p>Real category entry wins.</p>
  </div>
  <div class="c">
    <a href="https://x.ai/bot/beta"><b>Beta Bot</b></a>
    <span class="mk">Ada Lovelace</span>
    <p>Handles   extra   whitespace.</p>
  </div>
  <div class="c">
    <span class="mk">by Missing URL</span>
    <p>Incomplete card is dropped.</p>
  </div>
</div>
"""


class DirectoryParserTests(unittest.TestCase):
    def test_parses_typed_bot_entries(self) -> None:
        parser = DirectoryParser()
        parser.feed(SAMPLE_HTML)

        self.assertEqual(
            parser.entries,
            [
                BotEntry(
                    name="Alfred",
                    author="Robin Delta",
                    url="https://x.ai/bot/lead-in-copy",
                    description="Lead-in duplicate should lose to real category.",
                    category="From Brian Roemmele",
                ),
                BotEntry(
                    name="Only Lead-In",
                    author="Brian",
                    url="https://x.ai/bot/brian-only",
                    description="Kept when not filed elsewhere.",
                    category="From Brian Roemmele",
                ),
                BotEntry(
                    name="Alfred",
                    author="Robin Delta",
                    url="https://x.ai/bot/real-alfred",
                    description="Real category entry wins.",
                    category="Coding & Software",
                ),
                BotEntry(
                    name="Beta Bot",
                    author="Ada Lovelace",
                    url="https://x.ai/bot/beta",
                    description="Handles extra whitespace.",
                    category="Coding & Software",
                ),
            ],
        )

    def test_deduplicate_and_build_payload(self) -> None:
        parser = DirectoryParser()
        parser.feed(SAMPLE_HTML)

        deduped = deduplicate_entries(parser.entries)
        self.assertEqual(
            [(e.category, e.name, e.url) for e in deduped],
            [
                ("Coding & Software", "Alfred", "https://x.ai/bot/real-alfred"),
                ("Coding & Software", "Beta Bot", "https://x.ai/bot/beta"),
                ("From Brian Roemmele", "Only Lead-In", "https://x.ai/bot/brian-only"),
            ],
        )

        payload = build_payload(deduped, generated="2026-01-01T00:00:00+00:00")
        self.assertEqual(payload["total"], 3)
        self.assertEqual(
            payload["categories"],
            ["Coding & Software", "From Brian Roemmele"],
        )
        self.assertEqual(
            payload["entries"][0],
            {
                "name": "Alfred",
                "author": "Robin Delta",
                "url": "https://x.ai/bot/real-alfred",
                "description": "Real category entry wins.",
                "category": "Coding & Software",
            },
        )

    def test_card_field_enum_is_plain_enum(self) -> None:
        self.assertFalse(issubclass(CardField, str))
        self.assertEqual(
            {CardField.NAME, CardField.AUTHOR, CardField.DESCRIPTION},
            set(CardField),
        )


if __name__ == "__main__":
    unittest.main()
