"""What you read counts as watched on YouTube too (owner, 2026-12-31: "so it tracks my algorithm").

The extension (sync.js `tellWatched`) asks which to report, sends YouTube the reports its own player
sends (nothing plays), looks for them in the watch history and says which are there.

wl/youtube.json  {held: [ids], videos: {id: {asked, tries, at, done}}}
held: read before this began, reported only when scripts/youtube_watched.py asks for them.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import saved

SETTLE = timedelta(minutes=10)   # time to say "Not for me" or untick: YouTube can't be told to forget
AGAIN = timedelta(minutes=10)    # one handed out isn't handed to a second tab
TRIES = 3
AT_ONCE = 5

_lock = threading.Lock()


def load(root: Path) -> dict:
    try:
        return json.loads((root / "youtube.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}   # any other failure is an error: an empty file would report everything again


def _write(root: Path, data: dict) -> None:
    tmp = root / "youtube.json.tmp"
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    saved._replace(tmp, root / "youtube.json")


def read_only(ratings: dict, evals: dict) -> dict[str, str]:
    """{id: when}: finished by reading the summary alone. A video that was played is in the history already."""
    return {v: max(e.get("evaluated_at", ""), ratings[v].get("rated_at", "")) for v, e in evals.items()
            if e.get("consumed_via") == "gisted" and ratings.get(v, {}).get("watched") and not ratings[v].get("dropped")}


def take(root: Path, ratings: dict, evals: dict) -> list[str]:
    """The next to report, oldest read first. The first call ever holds back what had been read by then."""
    now = datetime.now().replace(microsecond=0)
    mine = read_only(ratings, evals)
    with _lock:
        data = load(root)
        held = data.setdefault("held", sorted(mine))
        videos = data.setdefault("videos", {})
        going = []
        for v in sorted(mine, key=mine.get):
            e = videos.get(v, {})
            if e.get("done") or e.get("tries", 0) >= TRIES or e.get("at", "") > (now - AGAIN).isoformat():
                continue
            if not e.get("asked") and (v in held or mine[v] > (now - SETTLE).isoformat()):
                continue
            videos[v] = {**e, "tries": e.get("tries", 0) + 1, "at": now.isoformat()}
            going.append(v)
            if len(going) == AT_ONCE:
                break
        _write(root, data)
    return going


def done(root: Path, ids: list[str]) -> None:
    """These are in the watch history, or gone from YouTube: nothing more to send."""
    with _lock:
        data = load(root)
        for v in ids:
            if v in data.get("videos", {}):
                data["videos"][v]["done"] = datetime.now().isoformat(timespec="seconds")
        _write(root, data)


def ask(root: Path, ids: list[str]) -> None:
    """Report these at the next chance, held back or given up on before."""
    with _lock:
        data = load(root)
        data.setdefault("videos", {}).update({v: {"asked": True} for v in ids})
        _write(root, data)


def failed(root: Path, ratings: dict, evals: dict) -> list[str]:
    """Reported TRIES times, never seen in the history, and still marked as read."""
    mine = read_only(ratings, evals)
    return [v for v, e in load(root).get("videos", {}).items()
            if v in mine and e.get("tries", 0) >= TRIES and not e.get("done")]
