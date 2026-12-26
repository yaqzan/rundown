"""Rules (owner, 2026-12-26): a list video's summary becomes a numbered one, and nothing else on its page is lost.

Hundreds of pages are rewritten at once, so a dropped part, paragraph, score or list item would go unnoticed.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import gist_write as G  # noqa: E402

TAIL = """

**Worth watching yourself**

- [1:00-2:00] **The launch.** {why}

**One more thing: A story**

It *ends* here.

Sources: [a.com](https://a.com)

**RATINGS**

```json
"""
RATINGS = {"video_id": "v", "funnel": 3, "watch_need": "adds", "reader_score": 71, "watch_parts": [{"start": "1:00", "why": "The launch"}]}
HEAD = "**Three things** — Someone · 9 min\n\n"
PAGE = HEAD + "It opens.\n\nIt goes on." + TAIL.format(why="The summary skips it.") + json.dumps(RATINGS) + "\n```\n"


class TestNumbered(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "summaries").mkdir()
        self.page = self.root / "summaries" / "0001-v.md"
        self.page.write_text(PAGE, encoding="utf-8")
        (self.root / "lists.json").write_text(json.dumps({"v": ["a", "b", "c", "d"]}), encoding="utf-8")
        self.enterContext(mock.patch.object(G, "ROOT", self.root))
        self.enterContext(mock.patch.object(G, "transcript", lambda v: "words"))

    def run_with(self, entries, parts=("Now it is worth it.",)):
        answers = [{"opening": "Look.", "items": [{"number": n, "heading": h, "text": t} for n, h, t in entries], "parts": list(parts)},
                   {"fixes": []}]
        with mock.patch.object(G, "ask", side_effect=answers):
            G.number_page("v", self.page)

    def test_only_the_summary_and_the_parts_wording_change(self):
        self.run_with([(4, "One", "x"), (3, "Two", ""), (2, "Three", "z"), (1, "Four", "**w**\n1. y")])
        want = HEAD + "Look.\n\n4. **One** x\n3. **Two**\n2. **Three** z\n1. **Four** w 1. y" + TAIL.format(why="Now it is worth it.")
        got = self.page.read_text(encoding="utf-8")
        self.assertTrue(got.startswith(want), got)
        self.assertEqual(json.loads(got[len(want):].split("\n```")[0]), {**RATINGS, "voice": 1, "numbered": 1})
        self.assertEqual((self.root / "summaries-before-numbered" / "0001-v.md").read_text(encoding="utf-8"), PAGE)

    def test_a_list_or_a_part_that_got_lost_leaves_the_page_alone(self):
        whole = [(n, f"H{n}", "x") for n in (1, 2, 3, 4)]
        for entries, parts in ((whole[:3], ("p",)), (whole, ())):
            with self.assertRaises(ValueError):
                self.run_with(entries, parts)
        self.assertEqual(self.page.read_text(encoding="utf-8"), PAGE)


if __name__ == "__main__":
    unittest.main()
