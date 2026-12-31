"""Videos you read before Rundown began telling YouTube about them (rundown/ytwatched.py).

    python scripts/youtube_watched.py                 # dry run: list them
    python scripts/youtube_watched.py --apply ID ...  # report these
    python scripts/youtube_watched.py --apply         # report all of them

The extension reports them a few at a time, about every half hour while a YouTube page is open.
New reads go by themselves. A given-up one can be asked for again by id.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rundown import ytwatched  # noqa: E402

ROOT = Path("wl")


def _read(name: str) -> dict:
    path = ROOT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ids", nargs="*")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()

    mine = ytwatched.read_only(_read("ratings.json"), _read("evals.json"))
    data = ytwatched.load(ROOT)
    videos = data.get("videos", {})
    wrong = [v for v in a.ids if v not in mine]
    if wrong:
        print("Not videos you finished by reading:", " ".join(wrong))
        return 1
    held = data.get("held", mine)   # before the server's first turn, all of it is the backlog
    todo = a.ids or [v for v in held if v in mine and not videos.get(v)]
    with (ROOT / "index.csv").open(newline="", encoding="utf-8-sig") as f:
        titles = {r["video_id"]: r.get("title") or "" for r in csv.DictReader(f)}
    for v in todo:
        print(f"  {v}  {titles.get(v, '')[:80]}")
    print(f"{len(todo)} read and not reported to YouTube")

    if not a.apply:
        print("DRY RUN - nothing written (--apply to report them)")
        return 0
    ytwatched.ask(ROOT, todo)
    print("Queued: they go while a YouTube page is open.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
