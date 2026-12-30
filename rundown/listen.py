"""A summary read aloud (owner, 2026-12-30).

scripts/speak.py makes one MP3 a summary with Kokoro, a free voice model that runs on this computer, in
its own environment (.venv-tts: it brings PyTorch along). Without that environment there is no Listen
button. The voices are wl/voice.json {"voice": "bm_george", "voices": [...]}: the one used unless another is
picked on the player, and the ones to pick from. Audio is kept in wl/audio/, or in RUNDOWN_AUDIO_DIR (.env).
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

from . import config
from .config import ROOT

SCRIPT = ROOT / "scripts" / "speak.py"
PYTHON = ROOT / ".venv-tts" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
DEFAULT_VOICE = "af_heart"
_lock = threading.Lock()
_one = threading.Semaphore(1)   # each run loads the model
_making: set[tuple[str, bool, str]] = set()
_failed: set[tuple[str, bool, str]] = set()


def voices(root: Path) -> list[str]:
    """The voices to pick from, the usual one first."""
    try:
        kept = json.loads((root / "voice.json").read_text(encoding="utf-8"))
        named = [kept["voice"], *kept.get("voices", [])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        named = []
    real = [v for v in dict.fromkeys(named) if re.fullmatch(r"[a-z]{2}_[a-z]+", str(v))]
    return real or [DEFAULT_VOICE]


def voice(root: Path, name: str = "") -> str:
    """`name` if it is one of them, else the usual one."""
    named = voices(root)
    return name if name in named else named[0]


def folder(root: Path) -> Path:
    elsewhere = config.get("RUNDOWN_AUDIO_DIR")
    return Path(elsewhere) if elsewhere else root / "audio"


def pages(root: Path, video_id: str, long: bool) -> list[Path]:
    """The files what is read comes from: the summary, and the long version beside it when that is asked for."""
    short = next((root / "summaries").glob(f"*-{video_id}.md"), None)
    if not short:
        return []
    return [p for p in (next((root / "long").glob(f"*-{video_id}.md"), None), short) if p] if long else [short]


def path(root: Path, video_id: str, long: bool, name: str = "") -> Path:
    return folder(root) / f"{video_id}.{name or voice(root)}{'.long' if long else ''}.mp3"


def fresh(root: Path, video_id: str, long: bool, name: str = "") -> Path | None:
    """The audio, unless there is none or the summary was written again since."""
    made, read = path(root, video_id, long, name), pages(root, video_id, long)
    if read and made.exists() and made.stat().st_mtime >= max(p.stat().st_mtime for p in read):
        return made
    return None


def spoken(page: str, long: str = "") -> str:
    """A summary file as words to say: no markup, ratings, sources or times to tap. `long`: the long version's
    text, read in place of the summary's own, with what stands under the summary kept."""
    page = page.split("**RATINGS**")[0]
    head = re.match(r"\*\*(.+?)\*\*\s*(?:—|-)\s*([^·\n]+)", page)
    body = page.split("\n", 1)[1] if head else page
    if long:
        under = re.search(r"\n\*\*One more thing[^\n]*", body)
        body = long + (body[under.start():] if under else "")
    out = [f"{head[1]}. From {head[2].strip()}."] if head else []
    skipping = False
    for line in body.split("\n"):
        line = line.strip()
        title = re.fullmatch(r"#{1,6}\s+(.*)|\*\*([^*]+)\*\*", line)
        if title:
            said = (title[1] or title[2]).strip()
            skipping = said.lower() == "worth watching yourself"   # times to tap, for someone looking
            line = "" if skipping else re.sub(r"(?i)^(one more thing): ", r"\1. ", said).rstrip(".:") + "."
        if skipping or not line or re.match(r"(?i)sources?:", line):
            continue
        line = re.sub(r"^(\d+\. )\*\*(.+?)\*\*\s*", lambda m: f"{m[1]}{m[2].rstrip('.:')}. ", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"`?\[\d+:[\d:]+(?:\s*[-–]\s*\d+:[\d:]+)?\]`?", "", line)
        out.append(re.sub(r"[*`]|^[-•]\s+", "", line).strip())
    return "\n".join(x for x in out if x)


def state(root: Path, video_id: str, long: bool = False, name: str = "") -> dict:
    """{state: done | making | failed | none | unavailable, voice, voices}; `made` tells one take of the audio from
    the next."""
    name = voice(root, name)
    said = {"voice": name, "voices": voices(root)}
    with _lock:
        if (video_id, long, name) in _making:
            return {"state": "making", **said}
        made = fresh(root, video_id, long, name)
        if made:
            return {"state": "done", "made": int(made.stat().st_mtime), **said}
        if not PYTHON.exists():
            return {"state": "unavailable", **said}
        return {"state": "failed" if (video_id, long, name) in _failed else "none", **said}


def ask(root: Path, video_id: str, long: bool = False, name: str = "") -> dict:
    now = state(root, video_id, long, name)
    if now["state"] in ("done", "making", "unavailable") or not pages(root, video_id, long):
        return now
    key = (video_id, long, now["voice"])
    with _lock:
        if key not in _making:
            _failed.discard(key)
            _making.add(key)
            threading.Thread(target=_work, args=(root, *key), daemon=True, name="listen").start()
    return {**now, "state": "making"}


def _run(root: Path, video_id: str, long: bool, name: str) -> str:
    done = subprocess.run(
        [str(PYTHON if PYTHON.exists() else sys.executable), str(SCRIPT), "--apply", "--voice", name,
         *(["--long"] if long else []), "--", video_id], cwd=root.parent, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.stdout + done.stderr


def _work(root: Path, video_id: str, long: bool, name: str) -> None:
    said = ""
    try:
        with _one:
            said = _run(root, video_id, long, name)
    except Exception as e:  # noqa: BLE001 - whoever pressed must hear that it didn't work
        said = f"{type(e).__name__}: {e}"
        print(f"listen {video_id}: {said}", file=sys.stderr)
    with _lock:
        _making.discard((video_id, long, name))
        if not fresh(root, video_id, long, name):
            _failed.add((video_id, long, name))
            with (root / "gist-write.log").open("a", encoding="utf-8") as log:
                log.write(f"--- {datetime.now():%Y-%m-%d %H:%M} audio for {video_id}\n{said[-2000:]}\n")
