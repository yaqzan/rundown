"""Ranking instead of scoring (owner, 2026-12-27): what gets stored, and what it is allowed to set off."""
import tempfile
import unittest
from pathlib import Path

from rundown import leaving, ranks


class RankingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_a_video_sits_where_it_was_put_and_nowhere_twice(self):
        """Rule: the list is the ranking. A wrong spot, a second tap or a damaged file must not be stored."""
        ranks.place(self.root, "enjoyment", "a")
        ranks.place(self.root, "enjoyment", "c", after="a")
        ranks.place(self.root, "enjoyment", "b", after="a")
        ranks.place(self.root, "enjoyment", "d", level="c")
        self.assertEqual(ranks.load(self.root)["enjoyment"], [["a"], ["b"], ["c", "d"]])
        for bad in ({"video_id": "a"}, {"video_id": "e", "after": "gone"}, {"video_id": "e", "level": "gone"}):
            with self.assertRaises(ValueError):
                ranks.place(self.root, "enjoyment", **bad)
        ranks.remove(self.root, "b", "enjoyment")
        with self.assertRaises(ValueError):   # a move that fails leaves it where it was
            ranks.place(self.root, "enjoyment", "a", after="gone", move=True)
        ranks.place(self.root, "enjoyment", "a", after="c", move=True)
        self.assertEqual(ranks.load(self.root)["enjoyment"], [["c", "d"], ["a"]])
        (self.root / "ranks.json").write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):   # not read as empty and written over
            ranks.place(self.root, "enjoyment", "f")

    def test_only_a_video_ranked_on_all_three_is_reviewed(self):
        """Rule: ranking takes the place of a grade, so it queues removal from Watch Later: only once it is complete,
        and without writing over what was said by hand."""
        ratings = {"a": {"watched": True, "rating": "D", "stage": "pre"}, "b": {"watched": True}}
        for axis in ranks.AXES:
            ranks.place(self.root, axis, "a")
        ranks.place(self.root, "enjoyment", "b")
        found = ranks.standings(ranks.load(self.root), ranks.eligible(ratings, ratings))
        mine = ranks.graded(ratings, found)
        self.assertEqual(leaving.states(self.root, mine, [], {}), {"a": "confirmed"})
        self.assertEqual((mine["a"]["rating"], mine["a"]["pre_rating"]), ("B", "D"))
        self.assertEqual(ratings["a"], {"watched": True, "rating": "D", "stage": "pre"})


if __name__ == "__main__":
    unittest.main()
