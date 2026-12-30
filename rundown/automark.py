"""What got watched or read without a press of Finish (owner, 2026-12-30: "The automatic is a good start").

Watched: YouTube's own progress bar at WATCHED per cent or more, read by the browser extension from the
watch history. Read: the board or the extension saw the summary scrolled or heard to its end (wl.html, content.js).
server.py does the marking. wl/auto.json keeps the videos ever marked here or unticked by hand (neither
is marked again), where the last history read began, and `found`: what had been watched before all this
(the first history read and one walk over Watch Later), which only scripts/auto_mark.py marks.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from . import saved, wlsync

WATCHED = 80   # YouTube draws at least 10 on anything opened, 100 on a finished one
KEPT = 200     # history ids remembered, to know where the last read began

_lock = threading.Lock()


def load(root: Path) -> dict:
    try:
        data = json.loads((root / "auto.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    # a file that can't be read is an error, not an empty one: what was unticked would be marked again
    return {"videos": {}, **data}


def _write(root: Path, data: dict) -> None:
    tmp = root / "auto.json.tmp"
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    saved._replace(tmp, root / "auto.json")


def note(root: Path, videos: dict[str, str | None], auto: bool = True) -> dict:
    """{id: the "how" filled in with the mark, or None}. auto: marked by itself; else unticked by hand. Either
    way it is never marked by itself again. Returns what each had before."""
    with _lock:
        data = load(root)
        before = {v: data["videos"].get(v, {}) for v in videos}
        data["videos"].update({v: {"auto": auto, "via": via, "at": datetime.now().isoformat(timespec="seconds")}
                               for v, via in videos.items()})
        _write(root, data)
    return before


def is_auto(root: Path, video_id: str) -> bool:
    """Its "watched" was put there by itself."""
    return bool(load(root)["videos"].get(video_id, {}).get("auto"))


def history(root: Path, rows: list[tuple[str, int]], end: bool) -> dict[str, str] | None:
    """rows: the watch history from the top, newest first, as far as it has been read. None: read on,
    it hasn't reached what was there last time. The first read ever only lists what it sees (`found`)."""
    watched = [v for v, percent in rows if percent >= WATCHED]
    with _lock:
        data = load(root)
        seen = set(data.get("history", []))
        ids = list(dict.fromkeys(v for v, _ in rows))
        if seen and not end and wlsync._reached(ids, seen) is None:
            return None
        data["history"] = ids[:KEPT]
        if not seen:   # watched some time before now: bulk, and nobody has looked at it
            data["found"] = sorted({*data.get("found", []), *watched})
        _write(root, data)
    old = set(data.get("found", []))
    return {v: "watched" for v in watched if v not in old}


def wants_catch_up(root: Path) -> bool:
    return "caught_up" not in load(root)


def catch_up(root: Path, rows: list[tuple[str, int]]) -> None:
    """The whole of Watch Later, once. Only kept: scripts/auto_mark.py shows it and marks it when told to."""
    with _lock:
        data = load(root)
        data["found"] = sorted({*data.get("found", []), *(v for v, percent in rows if percent >= WATCHED)})
        data["caught_up"] = datetime.now().isoformat(timespec="seconds")
        _write(root, data)
