"""Summaries read aloud, with Kokoro. Run it with .venv-tts's Python, from the repo root (INSTALL.md).

    .venv-tts/Scripts/python.exe scripts/speak.py <video_id>... --apply   # these (the Listen button does this)
    .venv-tts/Scripts/python.exe scripts/speak.py --all --apply           # every summary without audio yet
Without --apply it only says how many. --long reads the long version. The voice is wl/voice.json.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rundown import listen  # noqa: E402

ROOT = Path("wl")
RATE = 24000


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ids", nargs="*")
    p.add_argument("--all", action="store_true")
    p.add_argument("--long", action="store_true")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    ids = [f.stem.split("-", 1)[1] for f in sorted((ROOT / "summaries").glob("*-*.md"))] if a.all else a.ids
    todo = [v for v in ids if listen.pages(ROOT, v, a.long) and not listen.fresh(ROOT, v, a.long)]
    if not a.apply or not todo:
        print(f"{len(todo)} to read aloud as {listen.voice(ROOT)}" + ("" if a.apply else " (DRY RUN, --apply to make them)"))
        return 0

    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline

    name = listen.voice(ROOT)
    say = KPipeline(lang_code=name[0], repo_id="hexgrad/Kokoro-82M")
    pause = np.zeros(int(RATE * 0.35), dtype=np.float32)
    (ROOT / "audio").mkdir(exist_ok=True)
    failed = 0
    for n, video_id in enumerate(todo, 1):
        try:
            files = listen.pages(ROOT, video_id, a.long)
            written = max(f.stat().st_mtime for f in files)   # before reading: one rewritten meanwhile is made again
            read = [f.read_text(encoding="utf-8") for f in files]
            text = listen.spoken(read[-1], read[0] if len(read) > 1 else "")
            sound = [x for r in say(text, voice=name) for x in (r.audio.numpy(), pause)]
            out = listen.path(ROOT, video_id, a.long, name)   # the voice it was said in, whatever voice.json says by now
            part = out.with_suffix(f".{os.getpid()}.part")    # a press and --all may make the same one at once
            sf.write(part, np.concatenate(sound), RATE, format="MP3")
            os.utime(part, (written, written))
            part.replace(out)
            print(f"{n} of {len(todo)}  {video_id}  {sum(map(len, sound)) / RATE / 60:.1f} min", flush=True)
        except Exception as e:  # noqa: BLE001 - the next video may be fine
            failed += 1
            print(f"FAILED {video_id}: {type(e).__name__}: {e}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
