"""Your ranking of the videos you finished, on three axes (wl/ranks.json). Arbiter's way of doing it.

You never score a video (owner, 2026-12-27): you order six at a time, ties allowed, and once the backlog has had its
rounds a newly finished one is placed among the ranked ones (owner, 2026-12-29: one at a time for everything was "a
really slow sorting method"). Each axis keeps what you said, and every score is refit from all of it (recelo.py):

    {"enjoyment": [{"key": k, "tiers": [["id"], ["id", "id"]]},                      a round, best first
                   {"key": k, "placed": "id", "seed": 1040,                          one video placed
                    "pairs": [["winner", "loser", false]]}], "interest": [...], "utility": [...]}

"Rank again" adds a placement marked "again": what was said of that video before it stops counting, and stays in the
file, so Undo brings it back.

A placement keeps only the two neighbours, as Arbiter's does: the rest of the ladder came from the scores, and
storing it would feed the fit its own answer. Scores, the overall score and the S-D grade are never written down.
"""
from __future__ import annotations

import json
import os
import random
import threading
from collections import Counter
from collections.abc import Collection
from itertools import combinations
from pathlib import Path

from . import recelo

AXES = ("enjoyment", "interest", "utility")   # "interest" reads as Learn, "utility" as Use
SHARES = (("S", 7), ("A", 25), ("B", 40), ("C", 20), ("D", 8))   # of every 100 ranked, as Claude's grades are cut
SIZE = 6      # videos in a round
ROUNDS = 2    # rounds each video gets per axis before it counts as ranked (Arbiter asks 4: twice the clicks)
END_GAP = 50  # how far past the end of the list a video put first or last starts
_lock = threading.RLock()


def load(root: Path) -> dict[str, list[dict]]:
    """A damaged file raises: read as empty, the next round would write over every ranking."""
    try:
        with _lock:  # Windows can't replace a file while it is being read: a save would fail
            saved = json.loads((root / "ranks.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        saved = {}
    ranks = {a: saved.get(a, []) for a in AXES}
    for axis, records in ranks.items():
        if records and isinstance(records[0], list):   # one ordered list, as before rounds (2026-12-29): one round
            ranks[axis] = [{"key": "before-rounds", "tiers": records}]
    return ranks


def _write(root: Path, ranks: dict) -> None:
    tmp = root / "ranks.json.tmp"
    tmp.write_text(json.dumps(ranks), encoding="utf-8")
    os.replace(tmp, root / "ranks.json")


def _tiers(record: dict, ids: Collection[str]) -> list[list[str]]:
    return [kept for tier in record.get("tiers", []) if (kept := [v for v in tier if v in ids])]


def current(records: list[dict]) -> list[dict]:
    """What still counts: nothing said of a video before it was ranked again."""
    again: set[str] = set()
    out = []
    for r in reversed(records):
        if r.get("placed") in again:
            continue
        if again and "tiers" in r:
            r = {**r, "tiers": [kept for t in r["tiers"] if (kept := [v for v in t if v not in again])]}
        out.append(r)
        if r.get("again"):
            again.add(r["placed"])
    return out[::-1]


def rounds_had(records: list[dict], ids: Collection[str]) -> Counter:
    """How often each video has been judged. Being placed counts as all its rounds; being a neighbour in someone
    else's placement counts for nothing."""
    had: Counter = Counter()
    for r in current(records):
        if r.get("placed") in ids:
            had[r["placed"]] += ROUNDS
        flat = [v for tier in _tiers(r, ids) for v in tier]
        if len(flat) > 1:
            had.update(flat)
    return had


def fit(records: list[dict], ids: Collection[str]) -> dict[str, float]:
    """{video: score} for the ones that have been compared, best first."""
    sets, pairs, seeds = [], [], {}
    for r in current(records):
        tiers = _tiers(r, ids)
        if sum(map(len, tiers)) > 1:
            more_sets, more_pairs = recelo.decompose_ranking(tiers)
            sets += more_sets
            pairs += more_pairs
        pairs += [tuple(p) for p in r.get("pairs", []) if p[0] in ids and p[1] in ids]
        if r.get("placed") in ids:
            seeds[r["placed"]] = r["seed"]
    seen = sorted({v for p in pairs for v in p[:2]} | {m for _, members in sets for m in members})
    scores = recelo.fit_scores(seen, [seeds.get(v, recelo.DEFAULT_SEED_ELO) for v in seen], pairs=pairs, sets=sets).scores
    return dict(sorted(scores.items(), key=lambda kv: -kv[1]))


def record_round(root: Path, axis: str, key: str, tiers: list[list[str]], ids: Collection[str]) -> None:
    """Keep one round. ValueError for a second send of it, or videos that can't be ranked."""
    flat = [v for tier in tiers for v in tier]
    if not 2 <= len(flat) <= SIZE or len(set(flat)) != len(flat) or any(v not in ids for v in flat):
        raise ValueError("not a round of finished videos")
    with _lock:
        ranks = load(root)
        if any(r["key"] == key for r in ranks[axis]):
            raise ValueError("that round is already saved")
        ranks[axis].append({"key": key, "tiers": [t for t in tiers if t]})
        _write(root, ranks)


def place(root: Path, axis: str, key: str, video_id: str, ids: Collection[str], above: str | None = None,
          below: str | None = None, level: str | None = None, again: bool = False) -> None:
    """Put one video among the ranked: level with `level`, or between `above` and `below`, the two the page showed
    (only one of them at an end). `again` is "Rank again".

    ValueError if it has been judged already (a second tap) or a neighbour isn't ranked (a page that fell behind).
    """
    with _lock:
        ranks = load(root)
        records = ranks[axis]
        if any(r["key"] == key for r in records):
            raise ValueError("that one is already saved")
        if not again and rounds_had(records, ids)[video_id]:
            raise ValueError("that one is already ranked here")
        others = [v for v in ((level,) if level else (above, below)) if v]
        shown = set(fit(records, ids))
        if video_id not in ids or not others or len(set(others)) != len(others) or any(
                v == video_id or v not in shown for v in others):
            raise ValueError("the list has changed, so that spot is gone")
        scores = fit(records, set(ids) - {video_id})
        at = {v: scores.get(v, recelo.DEFAULT_SEED_ELO) for v in others}
        if level:
            pairs, seed = [[video_id, level, True]], at[level]
        else:
            pairs = ([[above, video_id, False]] if above else []) + ([[video_id, below, False]] if below else [])
            seed = ((at[above] + at[below]) / 2 if above and below
                    else at[above] - END_GAP if above else at[below] + END_GAP)
        records.append({"key": key, "placed": video_id, "seed": round(seed, 1), "pairs": pairs,
                        **({"again": True} if again else {})})
        _write(root, ranks)


def undo(root: Path, axis: str, key: str) -> None:
    """Take back one round or placement."""
    with _lock:
        ranks = load(root)
        ranks[axis] = [r for r in ranks[axis] if r["key"] != key]
        _write(root, ranks)


def eligible(ratings: dict, listed: Collection[str]) -> set[str]:
    """What can be ranked: finished, not put aside, and still in the library."""
    return {v for v, r in ratings.items() if r.get("watched") and not r.get("dropped") and v in listed}


def next_ask(ranks: dict, ids: set[str], want: str | None = None, skip: Collection[str] = (),
             rng: random.Random | None = None) -> dict | None:
    """What to ask next: {"axis", "place": video} or {"axis", "ids": [six]}, None when everything is ranked.

    A video finished after an axis was ranked is placed on it by itself; a backlog gets rounds. `want` is the video
    just finished, `skip` the ones put off for now."""
    rng = rng or random.Random()
    had = {a: rounds_had(ranks[a], ids) for a in AXES}
    new = {}
    for axis in AXES:
        owed = [v for v in ids if had[axis][v] < ROUNDS]
        fresh = [v for v in owed if not had[axis][v]]
        if len(owed) == len(fresh) < SIZE and len(ids) - len(owed) >= SIZE:
            new[axis] = sorted(v for v in fresh if v not in skip)
    waiting = sorted({v for vs in new.values() for v in vs}, key=lambda v: (v != want, v))
    if waiting:   # one video's three questions together
        return {"axis": next(a for a in AXES if waiting[0] in new.get(a, [])), "place": waiting[0]}
    for axis in AXES:
        n = had[axis]
        owed = [v for v in ids if n[v] < ROUNDS and v not in skip]
        if axis in new or not owed or len(ids) < 2:
            continue
        met = Counter(frozenset(pair) for r in ranks[axis] for pair in combinations(
            [v for t in _tiers(r, ids) for v in t], 2))
        six = [want if want in owed else min(owed, key=lambda v: (n[v], rng.random()))]
        while len(six) < min(SIZE, len(ids)):   # those short of rounds first, then ones these haven't met
            six.append(min((v for v in sorted(ids) if v not in six), key=lambda v: (
                n[v] >= ROUNDS, sum(met[frozenset((v, other))] for other in six), n[v], rng.random())))
        rng.shuffle(six)
        return {"axis": axis, "ids": six}
    return None


def rounds_left(ranks: dict, ids: set[str]) -> int:
    """About how many rounds of six are still to do, all axes together."""
    total = 0
    for axis in AXES:
        had = rounds_had(ranks[axis], ids)
        total += -(-sum(max(0, ROUNDS - had[v]) for v in ids) // SIZE)
    return total


def standings(ranks: dict, ids: set[str]) -> dict[str, dict]:
    """{video: {"axes": {axis: {score, pos, of}}, "overall", "grade"}}. Equal scores share a place. An axis shows
    once a video has been compared on it; the overall score and the grade wait until it has had its rounds on all
    three."""
    out: dict[str, dict] = {}
    full = set(ids)
    for axis in AXES:
        scores = {v: round(s) for v, s in fit(ranks[axis], ids).items()}
        had = rounds_had(ranks[axis], ids)
        full &= {v for v in scores if had[v] >= ROUNDS}
        for v, score in scores.items():
            out.setdefault(v, {"axes": {}, "overall": None, "grade": None})["axes"][axis] = {
                "score": score, "pos": 1 + sum(s > score for s in scores.values()), "of": len(scores)}
    means = {v: sum(a["score"] for a in out[v]["axes"].values()) / len(AXES) for v in full}
    values = list(means.values())
    for v, score in means.items():
        down = 100 * (sum(x > score for x in values) + values.count(score) / 2) / len(values)   # how far down, of 100
        cut = 0
        for grade, share in SHARES:
            cut += share
            if down < cut:
                break
        out[v]["overall"], out[v]["grade"] = round(score), grade
    return out


def graded(ratings: dict, found: dict) -> dict:
    """The ratings as the board reads them: a ranked video has the grade its place gives it. A copy: ratings.json
    keeps what was said by hand, and that stands until the video is ranked."""
    out = dict(ratings)
    for v, s in found.items():
        if s["grade"]:
            said = ratings.get(v, {})
            guess = {"pre_rating": said["rating"]} if said.get("rating") and said.get("stage") != "post" else {}
            out[v] = {**guess, **said, "rating": s["grade"], "stage": "post"}
    return out
