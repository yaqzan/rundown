"""Claude's take on a summary, only when asked for (owner, 2026-12-30).

A press starts scripts/gist_write.py --opinion behind the request, as summarize.py does for summaries;
the answer is kept in wl/opinions/<id>.json, so a second press costs nothing.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from .summarize import SCRIPT, has_summary

_lock = threading.Lock()
_two = threading.Semaphore(2)   # takes being written at once
_writing: set[str] = set()
_failed: dict[str, str] = {}


def state(root: Path, video_id: str) -> dict:
    """{state: done | writing | failed | none}, with take and sources when done, message when failed."""
    path = root / "opinions" / f"{video_id}.json"
    with _lock:
        if video_id in _writing:
            return {"state": "writing"}
        if path.exists():
            kept = json.loads(path.read_text(encoding="utf-8"))
            return {"state": "done", "take": kept["take"], "sources": kept["sources"]}
        if video_id in _failed:
            return {"state": "failed", "message": _failed[video_id]}
    return {"state": "none"}


def ask(root: Path, video_id: str) -> dict:
    """Start one unless it is there or on its way. None without a summary to have a take on."""
    now = state(root, video_id)
    if now["state"] in ("done", "writing"):
        return now
    if not has_summary(root, video_id):
        return {"state": "failed", "message": "There is no summary for this one yet."}
    with _lock:
        if video_id not in _writing:
            _failed.pop(video_id, None)
            _writing.add(video_id)
            threading.Thread(target=_work, args=(root, video_id), daemon=True, name="opinion").start()
    return {"state": "writing"}


def _run(root: Path, video_id: str) -> str:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--opinion", "--apply", "--", video_id], cwd=root.parent,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True,
        encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.stdout + done.stderr


def _work(root: Path, video_id: str) -> None:
    try:
        with _two:
            said = _run(root, video_id)
        if not (root / "opinions" / f"{video_id}.json").exists():
            with (root / "gist-write.log").open("a", encoding="utf-8") as log:
                log.write(f"--- {datetime.now():%Y-%m-%d %H:%M} take on {video_id}\n{said}")
    except Exception as e:  # noqa: BLE001 - whoever pressed must hear that it didn't work
        said = f"{type(e).__name__}: {e}"
        print(f"opinion {video_id}: {said}", file=sys.stderr)
    with _lock:
        _writing.discard(video_id)
        if not (root / "opinions" / f"{video_id}.json").exists():
            _failed[video_id] = ("Claude didn't answer (signed out, or over its limit). Try again later."
                                 if re.search(r"^FAILED \S+: ClaudeDown", said, re.M) else
                                 "The take didn't come out. wl/gist-write.log says why.")
