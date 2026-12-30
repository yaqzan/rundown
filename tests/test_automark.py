"""Rule (2026-12-30): marking by itself fills blanks only. A mark of the owner's, "Not for me" and an
unticked video are never overwritten, and nothing watched before the first read is marked unasked:
a video wrongly marked done drops out of the feed unnoticed.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rundown import server

NEW, TICKED, DROPPED, HALF, OLD = "new00000001", "ticked00001", "dropped0001", "half0000001", "old00000001"


class TestAutoMark(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name, value in {"_WL_ROOT": self.root, "_WL_RATINGS": self.root / "ratings.json",
                            "_WL_EVALS": self.root / "evals.json",
                            "_wl_index": lambda: {v: {} for v in (NEW, TICKED, DROPPED, HALF, OLD)}}.items():
            patcher = mock.patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def read(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def watched(self, rows=((NEW, 100), (TICKED, 100), (DROPPED, 100), (HALF, 40), (OLD, 100))):
        return server.wl_sync_watched(server._WlWatchedBody(rows=list(rows), end=True))["marked"]

    def test_blanks_only_and_an_untick_holds(self):
        server._wl_write_ratings({TICKED: {"watched": True}, DROPPED: {"dropped": True}})
        self.assertEqual(self.watched([(OLD, 100)]), [])   # the first read ever only lists
        self.assertEqual(self.watched(), [NEW])
        self.assertEqual(self.read("evals.json"), {NEW: {"consumed_via": "watched", "evaluated_at": mock.ANY}})
        server.wl_rate(server._WlRateBody(video_id=NEW, watched=None))
        self.assertEqual(self.watched(), [])
        self.assertNotIn(NEW, self.read("evals.json"))

    def test_not_for_me_wins_over_a_mark_that_came_by_itself(self):
        server.wl_auto(server._WlAutoBody(seen={NEW: "gisted"}))
        server._wl_write_ratings({**self.read("ratings.json"), TICKED: {"watched": True}})
        for vid in (NEW, TICKED):   # pressed on a page that hadn't heard of the mark
            server.wl_rate(server._WlRateBody(video_id=vid, dropped=True))
        ratings = self.read("ratings.json")
        self.assertEqual((ratings[NEW].get("dropped"), ratings[NEW].get("watched")), (True, None))
        self.assertEqual((ratings[TICKED].get("dropped"), ratings[TICKED].get("watched")), (None, True))


if __name__ == "__main__":
    unittest.main()
