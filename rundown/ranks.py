"""Your ranking of the videos you finished, on three axes (wl/ranks.json).

You never score a video (owner, 2026-12-27): you say where it goes among the ones already ranked, or what it ties
with. Each axis is one list, best first, ties side by side:

    {"enjoyment": [["id"], ["id", "id"]], "interest": [...], "utility": [...]}

The list is the ranking. Nothing is fitted to it, so a video sits exactly where it was put. The 800-1200 scores, the
overall score (their mean) and the S-D grade are worked out from the lists on every read and never written down.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Collection
from pathlib import Path

AXES = ("enjoyment", "interest", "utility")   # "interest" reads as Learn, "utility" as Use
SHARES = (("S", 7), ("A", 25), ("B", 40), ("C", 20), ("D", 8))   # of every 100 ranked, as Claude's grades are cut
_lock = threading.RLock()


def load(root: Path) -> dict[str, list[list[str]]]:
    """A damaged file raises: read as empty, the next placement would write over every ranking."""
    try:
        with _lock:  # Windows can't replace a file while it is being read: a placement would fail
            saved = json.loads((root / "ranks.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        saved = {}
    return {a: saved.get(a, []) for a in AXES}


def _write(root: Path, ranks: dict) -> None:
    tmp = root / "ranks.json.tmp"
    tmp.write_text(json.dumps(ranks), encoding="utf-8")
    os.replace(tmp, root / "ranks.json")


def place(root: Path, axis: str, video_id: str, after: str | None = None, level: str | None = None,
          move: bool = False) -> None:
    """Put a video on one axis: level with `level`, else right under `after`, else at the top. `move` takes it from
    where it was in the same write ("Rank again"), so its old place stands until a new one is saved.

    ValueError if it is already there (a second tap) or the neighbour isn't (a page that fell behind).
    """
    with _lock:
        ranks = load(root)
        if move:
            ranks[axis] = [kept for tier in ranks[axis] if (kept := [v for v in tier if v != video_id])]
        tiers = ranks[axis]
        where = {v: i for i, tier in enumerate(tiers) for v in tier}
        if video_id in where:
            raise ValueError("that one is already ranked here")
        other = level or after
        if other and other not in where:
            raise ValueError("the list has changed, so that spot is gone")
        if level:
            tiers[where[level]].append(video_id)
        else:
            tiers.insert(where[after] + 1 if after else 0, [video_id])
        _write(root, ranks)


def remove(root: Path, video_id: str, axis: str) -> None:
    """Take a video off one axis, to be placed again (Undo)."""
    with _lock:
        ranks = load(root)
        ranks[axis] = [kept for tier in ranks[axis] if (kept := [v for v in tier if v != video_id])]
        _write(root, ranks)


def eligible(ratings: dict, listed: Collection[str]) -> set[str]:
    """What can be ranked: finished, not put aside, and still in the library."""
    return {v for v, r in ratings.items() if r.get("watched") and not r.get("dropped") and v in listed}


def standings(ranks: dict, ids: set[str]) -> dict[str, dict]:
    """{video: {"axes": {axis: {score, pos, of}}, "overall", "grade"}}. Ties share a place and a score. The overall
    score and the grade need all three axes."""
    out: dict[str, dict] = {}
    for axis in AXES:
        tiers = [kept for tier in ranks[axis] if (kept := [v for v in tier if v in ids])]
        total, above = sum(map(len, tiers)), 0
        for tier in tiers:
            score = round(1200 - 400 * (above + len(tier) / 2) / total)
            for v in tier:
                out.setdefault(v, {"axes": {}, "overall": None, "grade": None})["axes"][axis] = {
                    "score": score, "pos": above + 1, "of": total}
            above += len(tier)
    full = {v: sum(a["score"] for a in s["axes"].values()) / len(AXES)
            for v, s in out.items() if len(s["axes"]) == len(AXES)}
    scores = list(full.values())
    for v, score in full.items():
        down = 100 * (sum(x > score for x in scores) + scores.count(score) / 2) / len(scores)   # how far down, of 100
        cut = 0
        for grade, share in SHARES:
            cut += share
            if down < cut:
                break
        out[v]["overall"], out[v]["grade"] = round(score), grade
    return out


def graded(ratings: dict, found: dict) -> dict:
    """The ratings as the board reads them: a video ranked on all three has the grade its place gives it. A copy:
    ratings.json keeps what was said by hand, and that stands until the video is ranked."""
    out = dict(ratings)
    for v, s in found.items():
        if s["grade"]:
            said = ratings.get(v, {})
            guess = {"pre_rating": said["rating"]} if said.get("rating") and said.get("stage") != "post" else {}
            out[v] = {**guess, **said, "rating": s["grade"], "stage": "post"}
    return out
