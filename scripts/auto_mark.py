"""Videos YouTube says you had watched before Rundown began noticing (the extension's first history read and
its one walk over Watch Later).

    python scripts/auto_mark.py            # dry run: list them
    python scripts/auto_mark.py --apply    # mark them finished, through the running server

New watches are marked by themselves (rundown/automark.py); only this old lot waits to be looked at.
Videos with a mark of yours, or ever unticked, are left alone.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path("wl")
SERVER = "http://127.0.0.1:7778"


def _read(name: str) -> dict:
    path = ROOT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()

    auto, ratings = _read("auto.json"), _read("ratings.json")
    if "found" not in auto:
        print("No catch-up read yet: reload the extension, then open YouTube.")
        return 1
    with (ROOT / "index.csv").open(newline="", encoding="utf-8-sig") as f:
        titles = {r["video_id"]: r.get("title") or "" for r in csv.DictReader(f)}
    todo = [v for v in auto["found"] if v in titles and v not in auto.get("videos", {})
            and "watched" not in ratings.get(v, {}) and not ratings.get(v, {}).get("dropped")]
    for v in todo:
        print(f"  {v}  {titles[v][:80]}")
    print(f"{len(todo)} watched on YouTube and not marked")

    if not a.apply:
        print("DRY RUN - nothing written (--apply to mark them)")
        return 0
    if not todo:
        return 0
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    for name in ("ratings", "evals"):
        if (ROOT / f"{name}.json").exists():
            shutil.copy2(ROOT / f"{name}.json", ROOT / f"{name}-before-auto-{stamp}.json")
    body = json.dumps({"seen": {v: "watched" for v in todo}}).encode()
    request = urllib.request.Request(SERVER + "/api/wl/auto", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as r:
        print(f"{len(json.load(r)['marked'])} marked")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
