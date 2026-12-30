"""Summaries read aloud, with Kokoro. Run it with .venv-tts's Python, from the repo root (INSTALL.md).

    .venv-tts/Scripts/python.exe scripts/speak.py <video_id>... --apply   # these (the Listen button does this)
    .venv-tts/Scripts/python.exe scripts/speak.py --all --apply           # every summary without audio yet
Without --apply it only says how many. The voices are wl/voice.json: --all makes every one of them, the usual
one first, long versions too, and takes days for a whole library; stopped, it carries on where it was. --voice
picks one, --long reads the long version of the ids.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from rundown import listen  # noqa: E402

ROOT = Path("wl")
RATE = 24000


def wanted(a: argparse.Namespace) -> list[tuple[str, str, bool]]:
    """(voice, video id, long version) still to make."""
    if a.all:
        ids = [f.stem.split("-", 1)[1] for f in sorted((ROOT / "summaries").glob("*-*.md"))]
        longs = [f.stem.split("-", 1)[1] for f in sorted((ROOT / "long").glob("*-*.md"))]
        named = [listen.voice(ROOT, a.voice)] if a.voice else listen.voices(ROOT)
        jobs = [(n, v, long) for n in named for long, these in ((False, ids), (True, longs)) for v in these]
    else:
        jobs = [(listen.voice(ROOT, a.voice or ""), v, a.long) for v in a.ids]
    return [(n, v, long) for n, v, long in jobs
            if listen.pages(ROOT, v, long) and not listen.fresh(ROOT, v, long, n)]


def changed() -> list[int]:
    """Moves when a summary is added or written again (they are put in place whole, never edited)."""
    return [(ROOT / d).stat().st_mtime_ns for d in ("summaries", "long") if (ROOT / d).exists()]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ids", nargs="*")
    p.add_argument("--all", action="store_true")
    p.add_argument("--long", action="store_true")
    p.add_argument("--voice", default="")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    todo = wanted(a)
    if not a.apply or not todo:
        print(f"{len(todo)} to read aloud, voices {', '.join(listen.voices(ROOT))}" + ("" if a.apply else " (DRY RUN, --apply to make them)"))
        return 0

    import numpy as np
    import soundfile as sf
    import torch
    from kokoro import KModel, KPipeline

    if a.all:   # for days: leave the other half of the processor to everything else
        torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
    model = KModel(repo_id="hexgrad/Kokoro-82M").eval()
    speakers = {}   # by language: a voice's first letter
    pause = np.zeros(int(RATE * 0.35), dtype=np.float32)
    listen.folder(ROOT).mkdir(parents=True, exist_ok=True)
    seen, failed, n = changed(), set(), 0
    while todo:
        # A summary written or rewritten during a run of days must not wait for the other voices: the list is
        # drawn up again, which puts it back at the front (about a minute on a whole library).
        if a.all and changed() != seen:
            seen = changed()
            todo = [job for job in wanted(a) if job not in failed]
            continue
        name, video_id, long = todo.pop(0)
        try:
            if listen.fresh(ROOT, video_id, long, name):
                continue   # made at a press meanwhile
            say = speakers.get(name[0]) or speakers.setdefault(name[0], KPipeline(lang_code=name[0], repo_id="hexgrad/Kokoro-82M", model=model))
            files = listen.pages(ROOT, video_id, long)
            written = max(f.stat().st_mtime for f in files)   # before reading: one rewritten meanwhile is made again
            read = [f.read_text(encoding="utf-8") for f in files]
            text = listen.spoken(read[-1], read[0] if len(read) > 1 else "")
            sound = [x for r in say(text, voice=name) for x in (r.audio.numpy(), pause)]
            out = listen.path(ROOT, video_id, long, name)
            part = out.with_suffix(f".{os.getpid()}.part")    # a press and --all may make the same one at once
            sf.write(part, np.concatenate(sound), RATE, format="MP3")
            os.utime(part, (written, written))
            part.replace(out)
            n += 1
            print(f"{n} made, {len(todo)} to go  {datetime.now():%H:%M}  {name}  {video_id}{' long' if long else ''}  "
                  f"{sum(map(len, sound)) / RATE / 60:.1f} min", flush=True)
        except Exception as e:  # noqa: BLE001 - the next video may be fine
            failed.add((name, video_id, long))
            print(f"FAILED {video_id} {name}: {type(e).__name__}: {e}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.stdout is None:   # pythonw, from the scheduled task
        os.chdir(REPO)
        sys.stdout = sys.stderr = open(ROOT / "speak.log", "a", encoding="utf-8", buffering=1)
        print(f"--- {datetime.now():%Y-%m-%d %H:%M}")
    sys.exit(main())
