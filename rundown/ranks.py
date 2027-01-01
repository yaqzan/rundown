"""Your ranking of the videos you finished: "Which was most worth your time?" (wl/ranks.json). Arbiter's way of doing it.

One question since 2027-01-01 (the owner said go); before, three: Enjoy, Learn and Use. The Enjoy answers count as answers to this
one. The file keeps all three as they were, under their old names.

You never score a video (owner, 2026-12-27): you order six at a time, ties allowed, and once the backlog has had its
rounds a newly finished one is placed among the ranked ones (owner, 2026-12-29: one at a time for everything was "a
really slow sorting method"). What you said is kept, and every score is refit from all of it (recelo.py):

    {"worth": [{"key": k, "tiers": [["id"], ["id", "id"]]},                      a round, best first
               {"key": k, "placed": "id", "seed": 1040,                          one video placed
                "pairs": [["winner", "loser", false]]}]}

"Rank again" adds a placement marked "again": what was said of that video before it stops counting, and stays in the
file, so Undo brings it back.

A placement keeps only the two neighbours, as Arbiter's does: the rest of the ladder came from the scores, and
storing it would feed the fit its own answer. Scores and the S-D grade are never written down.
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

SHARES = (("S", 7), ("A", 25), ("B", 40), ("C", 20), ("D", 8))   # of every 100 ranked, as Claude's grades are cut
SIZE = 6      # videos in a round
ROUNDS = 2    # rounds each video gets before it counts as ranked (Arbiter asks 4: twice the clicks)
END_GAP = 50  # how far past the end of the list a video put first or last starts
_lock = threading.RLock()


def _read(root: Path) -> dict:
    """A damaged file raises: read as empty, the next round would write over every ranking."""
    try:
        with _lock:  # Windows can't replace a file while it is being read: a save would fail
            return json.loads((root / "ranks.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def load(root: Path) -> list[dict]:
    saved = _read(root)
    records = saved.get("worth", saved.get("enjoyment", []))
    if records and isinstance(records[0], list):   # one ordered list, as before rounds (2026-12-29): one round
        return [{"key": "before-rounds", "tiers": records}]
    return records


def _write(root: Path, records: list[dict]) -> None:
    tmp = root / "ranks.json.tmp"
    tmp.write_text(json.dumps({**_read(root), "worth": records}), encoding="utf-8")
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


def record_round(root: Path, key: str, tiers: list[list[str]], ids: Collection[str]) -> None:
    """Keep one round. ValueError for a second send of it, or videos that can't be ranked."""
    flat = [v for tier in tiers for v in tier]
    if not 2 <= len(flat) <= SIZE or len(set(flat)) != len(flat) or any(v not in ids for v in flat):
        raise ValueError("not a round of finished videos")
    with _lock:
        records = load(root)
        if any(r["key"] == key for r in records):
            raise ValueError("that round is already saved")
        _write(root, [*records, {"key": key, "tiers": [t for t in tiers if t]}])


def place(root: Path, key: str, video_id: str, ids: Collection[str], above: str | None = None,
          below: str | None = None, level: str | None = None, again: bool = False) -> None:
    """Put one video among the ranked: level with `level`, or between `above` and `below`, the two the page showed
    (only one of them at an end). `again` is "Rank again".

    ValueError if it has been judged already (a second tap) or a neighbour isn't ranked (a page that fell behind).
    """
    with _lock:
        records = load(root)
        if any(r["key"] == key for r in records):
            raise ValueError("that one is already saved")
        if not again and rounds_had(records, ids)[video_id]:
            raise ValueError("that one is already ranked")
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
        _write(root, [*records, {"key": key, "placed": video_id, "seed": round(seed, 1), "pairs": pairs,
                                 **({"again": True} if again else {})}])


def undo(root: Path, key: str) -> None:
    """Take back one round or placement."""
    with _lock:
        _write(root, [r for r in load(root) if r["key"] != key])


def eligible(ratings: dict, listed: Collection[str]) -> set[str]:
    """What can be ranked: finished, not put aside, and still in the library."""
    return {v for v, r in ratings.items() if r.get("watched") and not r.get("dropped") and v in listed}


def next_ask(records: list[dict], ids: set[str], want: str | None = None, skip: Collection[str] = (),
             rng: random.Random | None = None) -> dict | None:
    """What to ask next: {"place": video} or {"ids": [six]}, None when everything is ranked.

    A video finished after the backlog was ranked is placed by itself; a backlog gets rounds. `want` is the video
    just finished, `skip` the ones put off for now."""
    rng = rng or random.Random()
    had = rounds_had(records, ids)
    owed = [v for v in ids if had[v] < ROUNDS]
    waiting = [v for v in owed if v not in skip]
    if not waiting or len(ids) < 2:
        return None
    if all(not had[v] for v in owed) and len(owed) < SIZE and len(ids) - len(owed) >= SIZE:
        return {"place": min(waiting, key=lambda v: (v != want, v))}
    met = Counter(frozenset(pair) for r in records for pair in combinations(
        [v for t in _tiers(r, ids) for v in t], 2))
    six = [want if want in waiting else min(waiting, key=lambda v: (had[v], rng.random()))]
    while len(six) < min(SIZE, len(ids)):   # those short of rounds first, then ones these haven't met
        six.append(min((v for v in sorted(ids) if v not in six), key=lambda v: (
            had[v] >= ROUNDS, sum(met[frozenset((v, other))] for other in six), had[v], rng.random())))
    rng.shuffle(six)
    return {"ids": six}


def rounds_left(records: list[dict], ids: set[str]) -> int:
    """About how many rounds of six are still to do."""
    had = rounds_had(records, ids)
    return -(-sum(max(0, ROUNDS - had[v]) for v in ids) // SIZE)


def standings(records: list[dict], ids: set[str]) -> dict[str, dict]:
    """{video: {"score", "pos", "of", "grade"}} for every video that has been compared. Equal scores share a place.
    The grade waits until it has had its rounds."""
    scores = {v: round(s) for v, s in fit(records, ids).items()}
    had = rounds_had(records, ids)
    ranked = [s for v, s in scores.items() if had[v] >= ROUNDS]

    def grade(score: int) -> str:
        down = 100 * (sum(x > score for x in ranked) + ranked.count(score) / 2) / len(ranked)   # how far down, of 100
        cut = 0
        for letter, share in SHARES:
            cut += share
            if down < cut:
                break
        return letter

    return {v: {"score": score, "pos": 1 + sum(s > score for s in scores.values()), "of": len(scores),
                "grade": grade(score) if had[v] >= ROUNDS else None} for v, score in scores.items()}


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
