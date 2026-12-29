"""Ranking instead of scoring (owner, 2026-12-27): what gets stored, and what it is allowed to set off."""
import random
import tempfile
import unittest
from pathlib import Path

from rundown import leaving, ranks


class RankingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ids = [f"v{i:02d}" for i in range(14)]   # best first, as the one ranking would have it

    def answer_rounds(self, ids: set, seed: int = 1) -> None:
        """Order whatever is asked by the videos' numbers until nothing is owed."""
        rng = random.Random(seed)
        for n in range(200):
            ask = ranks.next_ask(ranks.load(self.root), ids, rng=rng)
            if not ask or "place" in ask:
                return
            ranks.record_round(self.root, ask["axis"], f"k{seed}-{n}", [[v] for v in sorted(ask["ids"])], ids)
        self.fail("rounds never ended")

    def test_rounds_then_placing_keep_the_order_said(self):
        """Rule: a backlog is ordered six at a time and a later video lands between the two it was put between. A
        second send, a spot that is gone and a damaged file must not be stored."""
        old, late = set(self.ids) - {"v05"}, "v05"
        self.answer_rounds(old)
        saved = ranks.load(self.root)
        self.assertTrue(all(ranks.rounds_had(saved[a], old)[v] >= ranks.ROUNDS for a in ranks.AXES for v in old))
        order = list(ranks.fit(saved["enjoyment"], old))
        everyone = old | {late}
        self.assertEqual(ranks.next_ask(saved, everyone), {"axis": "enjoyment", "place": late})
        above, below = order[5], order[6]
        ranks.place(self.root, "enjoyment", "p", late, everyone, above=above, below=below)
        now = ranks.fit(ranks.load(self.root)["enjoyment"], everyone)
        self.assertTrue(now[above] > now[late] > now[below], (now[above], now[late], now[below]))
        self.assertEqual(ranks.load(self.root)["enjoyment"][-1]["pairs"],   # what was shown, not worked out again
                         [[above, late, False], [late, below, False]])
        for bad in ({"key": "p", "video_id": late, "above": above}, {"key": "q", "video_id": late, "above": above},
                    {"key": "q", "video_id": late, "again": True, "above": "gone"}):
            with self.assertRaises(ValueError):
                ranks.place(self.root, "enjoyment", ids=everyone, **bad)
        with self.assertRaises(ValueError):
            ranks.record_round(self.root, "enjoyment", "k1-0", [["v01"], ["v02"]], everyone)
        first, before = order[0], ranks.load(self.root)["enjoyment"]
        ranks.place(self.root, "enjoyment", "r", late, everyone, below=first, again=True)   # now at the top
        saved = ranks.load(self.root)["enjoyment"]
        self.assertEqual(sum("placed" in r for r in ranks.current(saved)), 1)
        self.assertGreater(ranks.fit(saved, everyone)[late], ranks.fit(saved, everyone)[order[1]])
        ranks.place(self.root, "enjoyment", "s", "v00", everyone, below=late, again=True)
        self.assertNotIn("v00", [v for r in ranks.current(ranks.load(self.root)["enjoyment"])
                                 for t in r.get("tiers", []) for v in t])   # its rounds no longer count,
        ranks.undo(self.root, "enjoyment", "s")
        ranks.undo(self.root, "enjoyment", "r")
        self.assertEqual(ranks.load(self.root)["enjoyment"], before)        # and Undo gives back everything
        (self.root / "ranks.json").write_text('{"enjoyment": [["v01"], ["v02"]]}', encoding="utf-8")
        self.assertEqual(list(ranks.fit(ranks.load(self.root)["enjoyment"], everyone)), ["v01", "v02"])
        (self.root / "ranks.json").write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):   # not read as empty and written over
            ranks.record_round(self.root, "enjoyment", "z", [["v01"], ["v02"]], everyone)

    def test_only_a_video_with_its_rounds_is_reviewed(self):
        """Rule: ranking takes the place of a grade, so it queues removal from Watch Later: only once a video has had
        its rounds on all three, and without writing over what was said by hand."""
        ratings = {v: {"watched": True} for v in self.ids[:6]}
        ratings["v00"] = {"watched": True, "rating": "D", "stage": "pre"}
        ids = set(ratings)
        six = [[v] for v in sorted(ids)]
        for axis in ranks.AXES:
            ranks.record_round(self.root, axis, "1" + axis, six, ids)
        half = ranks.standings(ranks.load(self.root), ids)
        self.assertEqual(leaving.states(self.root, ranks.graded(ratings, half), [], {}), {})
        for axis in ranks.AXES:
            ranks.record_round(self.root, axis, "2" + axis, six, ids)
        mine = ranks.graded(ratings, ranks.standings(ranks.load(self.root), ids))
        self.assertEqual(set(leaving.states(self.root, mine, [], {}).values()), {"confirmed"})
        self.assertEqual((mine["v00"]["rating"], mine["v00"]["pre_rating"]), ("A", "D"))
        self.assertEqual(ratings["v00"], {"watched": True, "rating": "D", "stage": "pre"})


if __name__ == "__main__":
    unittest.main()
