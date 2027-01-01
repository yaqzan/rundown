"""Ranking instead of scoring (owner, 2026-12-27): what gets stored, and what it is allowed to set off."""
import json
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
            ranks.record_round(self.root, f"k{seed}-{n}", [[v] for v in sorted(ask["ids"])], ids)
        self.fail("rounds never ended")

    def test_rounds_then_placing_keep_the_order_said(self):
        """Rule: a backlog is ordered six at a time and a later video lands between the two it was put between. A
        second send, a spot that is gone and a damaged file must not be stored."""
        old, late = set(self.ids) - {"v05"}, "v05"
        self.answer_rounds(old)
        saved = ranks.load(self.root)
        self.assertTrue(all(ranks.rounds_had(saved, old)[v] >= ranks.ROUNDS for v in old))
        order = list(ranks.fit(saved, old))
        everyone = old | {late}
        self.assertEqual(ranks.next_ask(saved, everyone), {"place": late})
        above, below = order[5], order[6]
        ranks.place(self.root, "p", late, everyone, above=above, below=below)
        now = ranks.fit(ranks.load(self.root), everyone)
        self.assertTrue(now[above] > now[late] > now[below], (now[above], now[late], now[below]))
        self.assertEqual(ranks.load(self.root)[-1]["pairs"],   # what was shown, not worked out again
                         [[above, late, False], [late, below, False]])
        for bad in ({"key": "p", "video_id": late, "above": above}, {"key": "q", "video_id": late, "above": above},
                    {"key": "q", "video_id": late, "again": True, "above": "gone"}):
            with self.assertRaises(ValueError):
                ranks.place(self.root, ids=everyone, **bad)
        with self.assertRaises(ValueError):
            ranks.record_round(self.root, "k1-0", [["v01"], ["v02"]], everyone)
        first, before = order[0], ranks.load(self.root)
        ranks.place(self.root, "r", late, everyone, below=first, again=True)   # now at the top
        saved = ranks.load(self.root)
        self.assertEqual(sum("placed" in r for r in ranks.current(saved)), 1)
        self.assertGreater(ranks.fit(saved, everyone)[late], ranks.fit(saved, everyone)[order[1]])
        ranks.place(self.root, "s", "v00", everyone, below=late, again=True)
        self.assertNotIn("v00", [v for r in ranks.current(ranks.load(self.root))
                                 for t in r.get("tiers", []) for v in t])   # its rounds no longer count,
        ranks.undo(self.root, "s")
        ranks.undo(self.root, "r")
        self.assertEqual(ranks.load(self.root), before)        # and Undo gives back everything
        (self.root / "ranks.json").write_text('{"enjoyment": [["v01"], ["v02"]]}', encoding="utf-8")
        self.assertEqual(list(ranks.fit(ranks.load(self.root), everyone)), ["v01", "v02"])
        (self.root / "ranks.json").write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):   # not read as empty and written over
            ranks.record_round(self.root, "z", [["v01"], ["v02"]], everyone)

    def test_the_enjoy_rounds_count_and_the_old_answers_stay(self):
        """Rule (owner, 2027-01-01): one question in place of three, keeping the Enjoy rounds already done. What was said
        on all three stays in the file."""
        ids = set(self.ids)
        old = {"enjoyment": [{"key": "a", "tiers": [["v01"], ["v02"]]}], "interest": [{"key": "b", "tiers": [["v02"], ["v01"]]}],
               "utility": []}
        (self.root / "ranks.json").write_text(json.dumps(old), encoding="utf-8")
        ranks.record_round(self.root, "c", [["v03"], ["v01"]], ids)
        self.assertEqual(list(ranks.fit(ranks.load(self.root), ids)), ["v03", "v01", "v02"])
        ranks.undo(self.root, "c")
        self.assertEqual(json.loads((self.root / "ranks.json").read_text(encoding="utf-8")), {**old, "worth": old["enjoyment"]})

    def test_only_a_video_with_its_rounds_is_reviewed(self):
        """Rule: ranking takes the place of a grade, so it queues removal from Watch Later: only once a video has had
        its rounds, and without writing over what was said by hand."""
        ratings = {v: {"watched": True} for v in self.ids[:6]}
        ratings["v00"] = {"watched": True, "rating": "D", "stage": "pre"}
        ids = set(ratings)
        six = [[v] for v in sorted(ids)]
        ranks.record_round(self.root, "1", six, ids)
        half = ranks.standings(ranks.load(self.root), ids)
        self.assertEqual(leaving.states(self.root, ranks.graded(ratings, half), [], {}), {})
        ranks.record_round(self.root, "2", six, ids)
        mine = ranks.graded(ratings, ranks.standings(ranks.load(self.root), ids))
        self.assertEqual(set(leaving.states(self.root, mine, [], {}).values()), {"confirmed"})
        self.assertEqual((mine["v00"]["rating"], mine["v00"]["pre_rating"]), ("A", "D"))
        self.assertEqual(ratings["v00"], {"watched": True, "rating": "D", "stage": "pre"})


if __name__ == "__main__":
    unittest.main()
