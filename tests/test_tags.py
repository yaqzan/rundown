"""Rule (2026-12-24): tagging never writes over an entry in wl/tags.json, so tags changed by hand stay.
The same for wl/shelf.json (2026-12-30).

A wrong entry stays for good: nothing tags that video again.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import gist_write  # noqa: E402


class TestTagVideos(unittest.TestCase):
    def test_only_untagged_videos_are_tagged(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "tag-list.json").write_text(json.dumps({"Science": {"Space": "stars", "Food": "cooking"}}), encoding="utf-8")
        (root / "tags.json").write_text(json.dumps({"mine": ["Food"], "emptied": []}), encoding="utf-8")
        rows = {v: {"title": v, "channel": "c"} for v in ("mine", "emptied", "new", "left-out")}
        answers = [{"n": 0, "tags": ["Space", "Space", "Gardening"]}, {"n": 9, "tags": ["Food"]}, {"n": -1, "tags": ["Food"]}]
        with mock.patch.object(gist_write, "ROOT", root), mock.patch.object(gist_write, "ask") as ask:
            ask.return_value = {"videos": answers}
            gist_write.tag_videos(rows)
            got = json.loads((root / "tags.json").read_text(encoding="utf-8"))
            self.assertEqual(got, {"mine": ["Food"], "emptied": [], "new": ["Space"]})
            gist_write.tag_videos(rows)
        self.assertIn("0. left-out (c)", ask.call_args.args[1])   # not answered: asked again, the others not
        self.assertNotIn("new (c)", ask.call_args.args[1])

    def test_a_shelf_life_set_by_hand_stays(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "shelf.json").write_text(json.dumps({"mine": "lasting"}), encoding="utf-8")
        rows = {v: {"title": v, "channel": "c"} for v in ("mine", "new")}
        with mock.patch.object(gist_write, "ROOT", root), mock.patch.object(gist_write, "ask") as ask:
            ask.return_value = {"videos": [{"n": 0, "shelf": "fast"}]}
            gist_write.shelve(rows)
        self.assertNotIn("mine", ask.call_args.args[1])
        self.assertEqual(json.loads((root / "shelf.json").read_text(encoding="utf-8")), {"mine": "lasting", "new": "fast"})


if __name__ == "__main__":
    unittest.main()
