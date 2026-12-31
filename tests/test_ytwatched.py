"""Rule (2026-12-31): YouTube is told "watched" only for a video finished by reading, never one played
or "Not for me", and never the backlog unasked.

YouTube's history feeds its recommendations, and a wrong report there goes unnoticed.
"""
import tempfile
import unittest
from pathlib import Path

from rundown import ytwatched

OLD = "2026-01-01T00:00:00"


class TestTake(unittest.TestCase):
    def test_only_what_was_read_and_asked_for(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ratings = {v: {"watched": True} for v in ("before", "read", "played", "unticked")}
        ratings["unticked"] = {}
        ratings["aside"] = {"dropped": True}
        evals = {v: {"consumed_via": "gisted", "evaluated_at": OLD} for v in ratings}
        self.assertEqual(ytwatched.take(root, {"before": ratings["before"]}, evals), [])   # the backlog is held back
        evals["played"]["consumed_via"] = "watched"
        self.assertEqual(ytwatched.take(root, ratings, evals), ["read"])
        ytwatched.ask(root, ["before"])
        self.assertEqual(ytwatched.take(root, ratings, evals), ["before"])


if __name__ == "__main__":
    unittest.main()
