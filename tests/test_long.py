"""Rules (owner, 2026-12-27): a new long video gets only the long summary; one that has a short summary keeps it, and the long
version is added beside it.

Dozens of pages are written unwatched, and a short summary lost to a long one would go unnoticed.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import gist_write as G  # noqa: E402
from rundown import public  # noqa: E402

ROW = {"video_id": "v", "title": "T", "channel": "C", "words": str(G.LONG_FROM), "duration_s": "", "transcript_file": "t.txt"}
SHORT = '**T** — C\n\nShort.\n\n**RATINGS**\n\n```json\n{"video_id": "v", "reader_score": 5}\n```\n'
LONG = "## One\n\n" + "word " * 2000 + "\n\n## Two\n\nThe end."


class TestLong(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "summaries").mkdir()
        (self.root / "lists.json").write_text('{"v": []}', encoding="utf-8")
        for name, value in (("ROOT", self.root), ("transcript", lambda v: "about\n\nwords"), ("chapters", lambda v: []),
                            ("pictures", lambda v: []), ("add_take", lambda *a: ("", [])), ("choose_parts", lambda *a: []),
                            ("index_rows", lambda: {"v": ROW}), ("ask", self.ask)):
            self.enterContext(mock.patch.object(G, name, value))
        self.enterContext(mock.patch.dict(G.os.environ))

    def ask(self, system, user, schema, *a, **k):
        fields = schema["properties"]
        return {"fixes": []} if "fixes" in fields else {"text": LONG if "## " in system else "word " * 400} if "text" in fields else {"reader_score": 1}

    def test_a_new_long_video_gets_only_the_long_one(self):
        page = G.render({**G.make("v", ROW, ""), "take": ("", [])}, {})
        self.assertIn("## Two", page)
        self.assertEqual(json.loads(G.FENCE.findall(page)[-1])["long"], 1)
        (self.root / "summaries" / "0001-v.md").write_text(page, encoding="utf-8")
        self.assertIn("## Two", G.make("v", ROW, "")["text"])   # --redo keeps it long

    def test_an_old_one_keeps_its_short_summary(self):
        page = self.root / "summaries" / "0001-v.md"
        page.write_text(SHORT, encoding="utf-8")
        G.long_pages([], 0, True)
        self.assertEqual(page.read_text(encoding="utf-8"), SHORT)
        self.assertIn("## Two", (self.root / "long" / "0001-v.md").read_text(encoding="utf-8"))
        self.assertNotIn("## ", G.make("v", ROW, "")["text"])   # --redo does not turn it into a long one

    def test_the_public_page_shows_the_chapters(self):
        """It drops every heading it doesn't know, with the text under it."""
        self.assertIn("The end.", public._story(LONG, "v", {"long": True}))


if __name__ == "__main__":
    unittest.main()
