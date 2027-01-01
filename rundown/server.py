"""Local web app + API, for you alone: over Tailscale, or behind a tunnel with a key.
With RUNDOWN_PUBLIC_HOST set, strangers get read-only video pages on that name (public.py).

Endpoints:
  GET /                    - UI (public)
  GET /api/health          - health probe (public)
  GET /manifest.webmanifest, /static/* - PWA assets (public)
  GET /api/transcript      - JSON extraction   (own devices, or API key)
  GET /go                  - plain text        (own devices, or API key)
  GET /wl                  - Watch Later board UI (public)
  GET /api/wl/list         - Watch Later board data      (own devices, or API key)
  POST /api/wl/rate        - set/clear rating/mode/stage/watched/dropped/user_score (own devices, or API key)
  GET /api/wl/gist         - per-video gist/summary text  (own devices, or API key)
  GET /api/wl/long         - the long version beside it, where there is one  (own devices, or API key)
  GET /api/wl/video        - one video and its summary, for the browser extension (own devices, or API key)
  GET /api/wl/excerpt      - per-video transcript excerpt (own devices, or API key)
  POST /api/wl/leaving     - say which watched videos may leave YouTube's Watch Later (own devices, or API key)
  POST /api/wl/clear       - answer for one topic of old videos, or take it back   (own devices, or API key)
  GET /api/wl/page?name=   - one topic page               (own devices, or API key)
  GET /api/wl/search?q=    - words in the summaries and transcripts (own devices, or API key)
  GET/POST /api/wl/shown   - today's draw and what was passed over; note more, or shuffle (own devices, or API key)
  POST /api/wl/eval        - set/clear a gist evaluation (enjoyment/interest/utility/watch_need/note);
                             watched:true in the same body also marks the video consumed (increment 15)
  POST /api/wl/queue       - add/remove a video from wl/gist-queue.json's pending queue
  GET/POST /api/wl/run     - a pasted link end to end: keep the transcript, write the summary; how it is going
  GET/POST /api/wl/opinion - Claude's take on one summary: ask for it, how it is going, what it says (own devices)
  GET/POST /api/wl/listen, GET /api/wl/audio - a summary read aloud: ask for it, how it is going, the MP3 (own devices)
  GET/POST /api/wl/sync, POST /api/wl/sync/due - new adds on Watch Later, read by the browser extension
  POST /api/wl/auto, POST /api/wl/sync/watched - mark what was read or watched (rundown/automark.py)
  POST /api/wl/youtube/next, /done - what was read, to be counted as watched on YouTube (rundown/ytwatched.py)
  GET /api/wl/rank/next         - what to ask next: six videos to order, or one to place (rundown/ranks.py)
  POST /api/wl/rank             - keep that answer
  POST /api/wl/unrank           - take one answer back
                             (its places are merged into every /api/wl/list video)

Security model: bind 127.0.0.1. With RUNDOWN_API_KEY set, the endpoints that do work
need it (bearer/X-API-Key, constant-time compare). Without one they answer only this
machine and your tailnet (_own_device), so a missing key never opens a public address.
A request on RUNDOWN_PUBLIC_HOST never reaches a route: `guard` hands it to public.py.
Per-IP rate limits keyed on CF-Connecting-IP, and a small concurrency cap so a
burst can't fan out Edge instances via the browser strategy.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
import math
import mimetypes
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

import anyio
from fastapi import FastAPI, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, data, leaving, listen, opinions, public, ranks, saved, search, shown, summarize, wlsync
from . import automark, ytwatched
from .extractors import ExtractionError, extract
from .models import Segment, TranscriptResult
from .gistparts import clean_parts
from .prompt import build_header, build_output, build_prompt
from .videoid import parse_video_id
from .wlrun import _classify

app = FastAPI(title="Rundown", docs_url=None, redoc_url=None)

# no-cache (not no-store): refreshes revalidate the HTML instead of showing a stale copy.
# DENY: with no key, another site could frame the board and trick a click on it.
_PAGE_HEADERS = {"Cache-Control": "no-cache", "X-Frame-Options": "DENY"}

_STATIC = Path(__file__).parent / "static"
mimetypes.add_type("font/woff2", ".woff2")
_static_files = StaticFiles(directory=_STATIC)
app.mount("/static", _static_files, name="static")


def _page(request: Request, name: str, **headers: str) -> Response:
    """A page of ours, or 304 when the browser already holds this version."""
    path = _STATIC / name
    response = _static_files.file_response(path, path.stat(), request.scope)
    response.headers.update({**_PAGE_HEADERS, **headers})
    return response

# --- protection ---------------------------------------------------------------

_PROTECTED = ("/api/transcript", "/go")
_EXTRACT_LIMIT = 15      # extraction requests / minute / IP
_GLOBAL_LIMIT = 120      # any request / minute / IP
_extract_sem = threading.Semaphore(2)
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_hits_swept = 0.0
_public_threads = anyio.CapacityLimiter(2)  # a flood of strangers must not use up the threads the owner's board needs


def _client_ip(request: Request) -> str:
    return (
        request.headers.get("CF-Connecting-IP")
        or (request.client.host if request.client else "?")
    )


def _rate_ok(key: str, limit: int, window: float = 60.0) -> bool:
    global _hits_swept
    now = time.monotonic()
    with _hits_lock:
        if now - _hits_swept > 60:  # or every address that ever called stays in memory
            _hits_swept = now
            for old in [k for k, times in _hits.items() if not times or now - times[-1] > 60]:
                del _hits[old]
        q = _hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


def _host(request: Request) -> str:
    # the raw header: request.url swaps a malformed Host for 127.0.0.1. A bare ":" is a port left empty.
    return re.sub(r":\d*$", "", request.headers.get("host", "").lower())


def _own_device(request: Request) -> bool:
    """No key set: only this machine and your tailnet (`tailscale serve`) get in.

    Everything arrives from 127.0.0.1, so it goes by what the proxies and the browser
    say: no public tunnel or Funnel, a loopback or .ts.net address (a site whose name
    was re-pointed at 127.0.0.1 has its own), and not a request made by another site."""
    h = request.headers
    if "cf-connecting-ip" in h or "tailscale-funnel-request" in h:
        return False
    host = _host(request)
    if host not in ("127.0.0.1", "localhost", "[::1]") and not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", host):
        return False
    return h.get("sec-fetch-site", "none") in ("same-origin", "none")


def _authorized(request: Request) -> bool:
    key = config.api_key()
    if not key:
        return _own_device(request)
    supplied = request.headers.get("X-API-Key", "")
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        supplied = supplied or auth[7:].strip()
    return bool(supplied) and hmac.compare_digest(supplied, key)


def _needs_auth(path: str) -> bool:
    """/api/transcript, /go, and the whole /api/wl surface."""
    return path in _PROTECTED or path.startswith("/api/wl")


@app.middleware("http")
async def guard(request: Request, call_next):
    ip = _client_ip(request)
    if not _rate_ok(f"g:{ip}", _GLOBAL_LIMIT):
        return JSONResponse(
            {"ok": False, "error": "rate_limited", "message": "Too many requests."},
            status_code=429,
        )
    path = request.url.path
    if config.public_host() and _host(request) == config.public_host():
        # A stranger, whoever they say they are: not even a key gets further than public.py on this name.
        return await anyio.to_thread.run_sync(
            public.reply, request.method, path, request.query_params.get("v", ""), config.public_host(), _public_video,
            limiter=_public_threads)
    if request.method == "POST" and path.startswith("/api/wl/") and data.using_examples(_WL_ROOT):
        return JSONResponse(
            {"ok": False, "error": "sample_data",
             "message": "The board is showing the sample corpus, which is read-only. "
                        "Run `python -m rundown init`, then restart the server."},
            status_code=409,
        )
    if _needs_auth(path):
        if not _authorized(request):
            if not config.api_key():
                return JSONResponse(
                    {"ok": False, "error": "own_devices_only",
                     "message": "Without RUNDOWN_API_KEY this only answers its own machine and your tailnet."},
                    status_code=403,
                )
            return JSONResponse(
                {"ok": False, "error": "unauthorized",
                 "message": "Missing or wrong API key (X-API-Key header)."},
                status_code=401,
            )
        # The 15/min extraction limiter guards the expensive strategy chain only (and the
        # POST that starts it for a pasted link); /api/wl reads are cheap (cached CSV/JSON),
        # so they get auth + the global limiter above but skip this one.
        fetches = path in _PROTECTED or (path in ("/api/wl/run", "/api/wl/opinion", "/api/wl/listen") and request.method == "POST")
        if fetches and not _rate_ok(f"x:{ip}", _EXTRACT_LIMIT):
            return JSONResponse(
                {"ok": False, "error": "rate_limited",
                 "message": "Extraction rate limit hit; wait a minute."},
                status_code=429,
            )
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"   # the /static copies of the pages too: a framed one invites a click
    if path.startswith("/static/fonts/") and response.status_code in (200, 304):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"   # a changed font gets a new name
    return response


app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)   # after guard, so around it: the phone's way in is slow


# --- routes -------------------------------------------------------------------


@app.get("/")
def index(request: Request):
    # /?url= starts a summary by itself, which spends Claude usage. When another website sent the
    # visit, mark it &ask=1 so the page waits for a click. Typed, bookmarked and our own say otherwise.
    q = request.query_params
    if "url" in q and "ask" not in q and request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
        return RedirectResponse(f"/?{request.url.query}&ask=1", status_code=303)
    # no-cache (not no-store): browser refreshes always revalidate the HTML shell
    # against the server instead of serving a stale copy. /static/* stays cacheable.
    return _page(request, "index.html")


@app.get("/jobs.js")
def jobs_js(request: Request):
    """Shared by both pages. Not from /static: a browser may keep an old copy of those."""
    return _page(request, "jobs.js", **{"Content-Type": "text/javascript; charset=utf-8"})   # Windows may call it text/plain


@app.get("/api/health")
def health():
    return {"ok": True, "auth": bool(config.api_key()), "sample_data": data.using_examples(_WL_ROOT)}


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse(
        {
            "name": "Rundown",
            "short_name": "Rundown",
            "description": "YouTube transcripts, and your Watch Later list graded and gisted",
            "start_url": "/wl",  # the home-screen icon opens the list
            "scope": "/",
            "display": "standalone",
            "background_color": "#161412",
            "theme_color": "#161412",
            "icons": [
                {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"},
            ],
        },
        media_type="application/manifest+json",
    )


def _saved_transcript(vid: str) -> TranscriptResult | None:
    """The one already in wl/, so that a pasted link needs no YouTube. None: not there, or unreadable."""
    row = _wl_index().get(vid) or {}
    try:
        words = (_WL_ROOT / row["transcript_file"]).read_text(encoding="utf-8").split("\n\n", 1)[1]
    except (KeyError, OSError, IndexError):
        return None
    lines, length, times = [x for x in words.splitlines() if x.strip()], _wl_parse_int(row.get("duration_s")), "estimated"
    try:
        segments = [Segment(at, text) for at, text in
                    json.loads((_WL_ROOT / "details" / f"{vid}.json").read_text(encoding="utf-8"))["segments"]]
        times = "real"
    except (OSError, ValueError, KeyError):
        # Older ones have no times: by place in the text, right to about 10 seconds (watch-later.md).
        total, before, segments = max(1, sum(map(len, lines))), 0, []
        for x in lines:
            segments.append(Segment(before / total * (length or 0), x))
            before += len(x)
    if not segments:
        return None
    return TranscriptResult(
        video_id=vid, url=row.get("url") or f"https://www.youtube.com/watch?v={vid}", strategy="saved",
        language=row.get("language") or "", is_generated={"True": True, "False": False}.get(row.get("generated") or ""),
        title=row.get("title") or "", channel=row.get("channel") or "", upload_date=row.get("upload_date") or "",
        duration=length, segments=segments, notes=[f"saved: from your list, {times} times, YouTube not asked"])


def _do_extract(url: str, strategy: str, lang: str):
    """Shared by /api/transcript and /go. Returns TranscriptResult or Response."""
    try:
        vid = parse_video_id(url)
    except ValueError as e:
        return JSONResponse(
            {"ok": False, "error": "bad_url", "message": str(e)}, status_code=400
        )

    if strategy == "auto" and lang == "en":
        kept = _saved_transcript(vid)
        if kept:
            return kept

    if not _extract_sem.acquire(timeout=90):
        return JSONResponse(
            {"ok": False, "error": "busy",
             "message": "Too many extractions in flight; try again shortly."},
            status_code=503,
        )
    try:
        langs = tuple(dict.fromkeys([lang, "en"]))
        return extract(vid, strategy=strategy, langs=langs)
    except ExtractionError as e:
        return JSONResponse(
            {"ok": False, "error": "extraction_failed",
             "message": "All extraction strategies failed.", "notes": e.notes},
            status_code=502,
        )
    finally:
        _extract_sem.release()


@app.get("/api/transcript")
def api_transcript(url: str, strategy: str = "auto", lang: str = "en"):
    r = _do_extract(url, strategy, lang)
    if isinstance(r, JSONResponse):
        return r
    return {
        "ok": True,
        **r.to_dict(),
        "transcript": r.text,
        "transcript_ts": r.text_with_timestamps,
        "header": build_header(r),
    }


@app.get("/go", response_class=PlainTextResponse)
def go(url: str, prompt: bool = False, timestamps: bool = False,
       strategy: str = "auto", lang: str = "en"):
    """Plain-text endpoint for curl / Apple Shortcuts."""
    r = _do_extract(url, strategy, lang)
    if isinstance(r, JSONResponse):
        return PlainTextResponse(
            f"error: {r.body.decode('utf-8', 'replace')}", status_code=r.status_code
        )
    if prompt:
        return build_prompt(r, timestamps=timestamps)
    return build_output(r, timestamps=timestamps, header=True)


# --- watch later board ---------------------------------------------------------

# <repo>/wl when it exists (your corpus, gitignored), else the read-only
# sample in examples/wl - decided once at startup, so restart after `init`.
# The board reads whatever the wlrun sweep (possibly running right now) is
# writing into wl/.
_WL_ROOT = data.wl_root()
_WL_RATINGS = _WL_ROOT / "ratings.json"
_WL_EVALS = _WL_ROOT / "evals.json"
_WL_GIST_QUEUE = _WL_ROOT / "gist-queue.json"
# Videos no longer on the list (scripts/mark_left.py): {id: {state: removed|gone}}
_WL_LEFT = _WL_ROOT / "left.json"
_WL_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_WL_RATING_LETTERS = {"S", "A", "B", "C", "D"}
_WL_MODE_VALUES = {"watch", "gist"}
_WL_STAGE_VALUES = {"pre", "post"}
_WL_EDITABLE_FIELDS = ("rating", "mode", "stage", "watched", "dropped", "user_score")
_WL_WATCH_NEED_VALUES = {"gist-was-enough", "watch-added", "watch-essential"}
_WL_EVAL_STAR_FIELDS = ("enjoyment", "interest", "utility")
# consumed_via (increment 16): "watched"|"gisted"|"both"|None - how they took the video
# in (the review's two toggles). Part of the same store/endpoint as the star
# fields, not a separate concept.
_WL_CONSUMED_VIA_VALUES = {"watched", "gisted", "both"}
_WL_EVAL_EDITABLE_FIELDS = _WL_EVAL_STAR_FIELDS + ("watch_need", "note", "consumed_via")
# "Has a real eval" for counting purposes deliberately excludes consumed_via
# itself (mirrors the client's own hasEval(), which never looks at it either)
# - a video isn't "evaluated" just because consumed_via got set somehow.
_WL_EVAL_CONTENT_FIELDS = _WL_EVAL_STAR_FIELDS + ("watch_need", "note")
_wl_ratings_lock = threading.Lock()
_wl_evals_lock = threading.Lock()
_wl_queue_lock = threading.Lock()
_wl_cache_lock = threading.Lock()
_wl_cache: tuple | None = None  # (sig, payload) - sig is a tuple of (path, mtime_ns|None)
_wl_body_lock = threading.Lock()
_wl_body: tuple | None = None  # (payload, the same as JSON bytes, its ETag)
_wl_gists_cache_lock = threading.Lock()
_wl_gists_cache: tuple | None = None  # (summaries_dir_mtime_ns|None, {video_id: post_dict})
_wl_gist_files: dict[str, tuple] = {}  # file name -> ((mtime_ns, size), post_dict|None)
def _wl_parse_int(s: str | None) -> int | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _wl_parse_float(s: str | None) -> float | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _wl_read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _wl_last_by_id(rows: list[dict]) -> dict[str, dict]:
    """Collapse to the last row per video_id, in file order (later rows win)."""
    by_id: dict[str, dict] = {}
    for r in rows:
        vid = (r.get("video_id") or "").strip()
        if vid:
            by_id[vid] = r
    return by_id


def _wl_load_ratings() -> dict:
    try:
        return json.loads(_WL_RATINGS.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _wl_load_left() -> dict[str, str]:
    try:
        return {k: v.get("state") for k, v in json.loads(_WL_LEFT.read_text(encoding="utf-8")).items()}
    except (FileNotFoundError, json.JSONDecodeError, AttributeError):
        return {}


def _wl_write_ratings(data: dict) -> None:
    """Atomic write: temp file in the same dir, then os.replace."""
    _WL_RATINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = _WL_RATINGS.with_name(_WL_RATINGS.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _WL_RATINGS)


def _wl_load_evals() -> dict:
    try:
        return json.loads(_WL_EVALS.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _wl_write_evals(data: dict) -> None:
    """Atomic write: temp file in the same dir, then os.replace - same pattern
    as _wl_write_ratings."""
    _WL_EVALS.parent.mkdir(parents=True, exist_ok=True)
    tmp = _WL_EVALS.with_name(_WL_EVALS.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _WL_EVALS)


def _wl_load_queue() -> dict:
    """Same schema as scripts/gist_queue.py's own load(): {queue, done,
    skipped} - queue is a LIST of {video_id,title,added_by,status,...}
    entries (front = index 0), not a dict keyed by id. Unknown top-level keys
    (e.g. curated_at, present in the real file) are preserved as-is since this
    loads the whole dict and only ever mutates the "queue" list."""
    try:
        data = json.loads(_WL_GIST_QUEUE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"queue": [], "done": [], "skipped": []}
    except (FileNotFoundError, json.JSONDecodeError):
        return {"queue": [], "done": [], "skipped": []}
    data.setdefault("queue", [])
    data.setdefault("done", [])
    data.setdefault("skipped", [])
    return data


def _wl_write_queue(data: dict) -> None:
    """Atomic write: temp file + os.replace. Mirrors gist_queue.py's own
    save() byte-for-byte (indent=1, no sort_keys, .with_suffix(".json.tmp"))
    so a script run manually against this file sees the same formatting."""
    _WL_GIST_QUEUE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _WL_GIST_QUEUE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, _WL_GIST_QUEUE)


def _wl_set_or_clear(entry: dict, key: str, value) -> None:
    """None clears the field (pop); anything else - including False/0 - is stored
    as-is, so explicit falsy values are distinguishable from "never set"."""
    if value is None:
        entry.pop(key, None)
    else:
        entry[key] = value


def _wl_dir_ids(dir_path: Path, suffix: str) -> set[str]:
    """video_ids present as NNNN-<video_id><suffix> files in dir_path."""
    if not dir_path.is_dir():
        return set()
    out: set[str] = set()
    with os.scandir(dir_path) as entries:  # not iterdir: its is_file() asks the disk about every file (half a second)
        for entry in entries:
            name = entry.name
            if name.endswith(suffix) and "-" in name and entry.is_file():
                out.add(name[: -len(suffix)].split("-", 1)[1])
    return out


# --- gist RATINGS parsing (wl/summaries/*.md -> per-video "post" object) ------
# Real gist files aren't perfectly consistent: most use "## RATINGS" followed
# by a multi-line ```json fence, but some have NO heading directly before the
# fence at all, and at least one predates the "## RATINGS" convention entirely
# and uses bold "**RATINGS**" plus a single-line fence. The heading is
# therefore OPTIONAL here, and the match is anchored to the true end of the
# file (\Z, not $) so it's always the LAST fenced block that's picked up -
# mirrors the equivalent client-side parser in wl.html exactly.
_WL_RATINGS_FENCE_RE = re.compile(
    r"\n{0,2}(?:#{1,6}\s*RATINGS\s*\n+|\*\*RATINGS\*\*\s*\n*)?```json\s*\n?(.*?)```",
    re.IGNORECASE | re.DOTALL,
)
# Fallback used only for the pilot gists that predate explicit expect/watch_why
# keys in the RATINGS json itself - any FUTURE gist writes those keys directly.
_WL_HEADING_LINE_RE = re.compile(r"^(?:#{1,6}\s+\S.*|\*\*[^*\n]+\*\*\s*)$", re.MULTILINE)
# No trailing $ here (unlike _WL_HEADING_LINE_RE above) - at least one real
# file writes "**WATCH VERDICT**: Unnecessary. ..." with the verdict text
# starting inline on the SAME line as the heading, rather than the heading
# alone on its own line followed by a blank line and then the text.
_WL_WATCH_VERDICT_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s*WATCH VERDICT\s*:?\s*|\*\*WATCH VERDICT\*\*\s*:?\s*)",
    re.IGNORECASE | re.MULTILINE,
)
# Words that commonly precede a period without ending a sentence, so a naive
# split on "." doesn't fire mid-abbreviation ("Dr.", "vs.") or mid-initial.
_WL_ABBREVIATIONS = {
    "dr", "mr", "mrs", "ms", "vs", "approx", "eg", "ie", "etc", "no", "vol",
    "st", "jr", "sr", "prof", "capt", "gen", "sen", "rep", "gov", "inc", "co",
}


def _wl_first_substantial_sentence(text: str) -> str | None:
    """First sentence with more than 2 words, ending at the first "real"
    sentence-ending punctuation. Skips periods that are actually a decimal
    point (digit right after), an abbreviation, or a single initial (both
    checked against the word immediately before the period) - otherwise
    "29.4 lbs" or "Dr. Smith" would be mistaken for sentence boundaries. Also
    skips a bare one/two-word verdict lead-in ("Unnecessary.") in WATCH
    VERDICT sections, favoring the fuller explanation that follows it."""
    flat = " ".join(text.split())
    if not flat:
        return None
    start = 0
    for m in re.finditer(r"[.!?]", flat):
        pos = m.start()
        if m.group(0) == ".":
            nxt = flat[pos + 1: pos + 2]
            if nxt.isdigit():
                continue  # decimal point, e.g. "29.4"
            before = flat[:pos]
            wm = re.search(r"([A-Za-z]+)$", before)
            if wm and (len(wm.group(1)) == 1 or wm.group(1).lower() in _WL_ABBREVIATIONS):
                continue  # abbreviation or initial, not a real sentence end
        candidate = flat[start: pos + 1].strip()
        if len(candidate.split()) > 2:
            return candidate
        # Short candidate (e.g. a bare "Unnecessary." verdict lead-in) -
        # skipped, and the NEXT candidate starts fresh after it rather than
        # re-including it (otherwise the skipped fragment would just get
        # silently re-prepended onto whatever sentence follows it).
        start = pos + 1
    tail = flat[start:].strip()
    return tail or flat


def _wl_fallback_expect(text: str) -> str | None:
    """First non-heading sentence of the file - the description right after
    the "**Title** - Channel . Duration . WPM" byline line."""
    parts = text.split("\n", 1)
    body = parts[1].lstrip("\n") if len(parts) > 1 else ""
    m = _WL_HEADING_LINE_RE.search(body)
    lead = body[: m.start()] if m else body
    return _wl_first_substantial_sentence(lead)


def _wl_fallback_watch_why(text: str) -> str | None:
    """First sentence of the WATCH VERDICT section, truncated to 70 chars."""
    m = _WL_WATCH_VERDICT_HEADING_RE.search(text)
    if not m:
        return None
    rest = text[m.end():]
    nxt = _WL_HEADING_LINE_RE.search(rest)
    section = rest[: nxt.start()] if nxt else rest
    sentence = _wl_first_substantial_sentence(section)
    return sentence[:70] if sentence else None


def _wl_number(x) -> float | None:
    """A score as the page may use it. The model that wrote it had read a stranger's transcript: text is dropped."""
    return x if type(x) in (int, float) and math.isfinite(x) else None  # json reads NaN, and a page can't


def _wl_parse_gist_post(text: str) -> dict | None:
    """Extracts the trailing fenced ```json RATINGS block and shapes it into
    the client's "post" object. Returns None on ANY failure (missing fence,
    malformed json, unexpected shape) - a gist that fails to parse just has no
    "post" data merged into the payload, never a 500.

    Takes the LAST fence match, not "search()"'s first: the mass-production
    pipeline occasionally leaks trailing tool-call artifacts (literal
    "</content></invoke>" text) after the closing fence, which broke an
    earlier \\Z (true-end-of-string) anchor here entirely. Not anchoring to
    the end at all and instead preferring the last match is robust to both
    that trailing garbage AND the hypothetical case of an earlier, unrelated
    fenced block appearing before the real RATINGS one."""
    try:
        matches = list(_WL_RATINGS_FENCE_RE.finditer(text))
        if not matches:
            return None
        m = matches[-1]
        raw = json.loads(m.group(1).strip())
        if not isinstance(raw, dict):
            return None

        pu_raw = raw.get("predicted_user")
        if not isinstance(pu_raw, dict):
            pu_raw = {}
        predicted_user = {
            "enjoyment": _wl_number(pu_raw.get("enjoyment")),
            "interest": _wl_number(pu_raw.get("interest")),
            "utility": _wl_number(pu_raw.get("utility")),
        }

        purpose = raw.get("purpose")
        if not isinstance(purpose, list):
            purpose = []

        expect = raw.get("expect") or _wl_fallback_expect(text)
        watch_why = raw.get("watch_why") or _wl_fallback_watch_why(text)

        # Time-saved stat (increment 22 item 3, the salvage from the deleted
        # WATCH VERDICT prose section): read_min from the gist BODY's own
        # word count only - everything before the LAST (RATINGS) fence match,
        # so neither the json block itself nor any trailing tool-call
        # artifact garbage after it (see this function's docstring) inflates
        # the estimate. 230 wpm is a standard adult silent-reading rate.
        # saved_min needs this video's duration_s, which isn't known here -
        # finished in _wl_build_payload, which has both this dict and the
        # row's duration_s in scope.
        body_word_count = len(text[:m.start()].split())
        read_min = round(body_word_count / 230) if body_word_count else 0

        return {
            "grade": raw.get("post_grade"),
            "mode": raw.get("post_mode"),
            "watch_need": raw.get("watch_need"),
            "watch_why": watch_why,
            "watch_whole": raw.get("watch_whole") is True,
            "expect": expect,
            "claude_interest": _wl_number(raw.get("claude_interest")),
            "claude_score": _wl_number(raw.get("claude_score")),
            # How good it is for the reader, 0-100: what the grade is cut from, and the order inside one.
            "score": _wl_number(raw.get("reader_score")),
            "predicted_user": predicted_user,
            "purpose": purpose,
            "confidence": _wl_number(raw.get("confidence")),
            "read_min": read_min,
            "long": bool(raw.get("long")),   # its only summary is the long one, in chapters
            # Optional (increment 22): overturn/worth-the-time reasoning for
            # long videos, salvaged from the same deleted section. Absent on
            # nearly all of the 435 already-stripped gists for now - None,
            # never an empty string, so the client's truthy check is simple.
            "verdict_note": raw.get("verdict_note") or None,
            # As written; checked against the video's length in _wl_build_payload.
            "watch_parts": raw.get("watch_parts"),
            "title_delivers": raw.get("title_delivers") if raw.get("title_delivers") in ("partly", "no") else None,
            "title_answer": str(raw.get("title_answer") or "")[:300] if raw.get("title_delivers") in ("partly", "no") else None,
            # The same answer where the title does deliver. Its own key: the extension prints the one above outright.
            "title_says": str(raw.get("title_answer") or "")[:300] if raw.get("title_delivers") == "yes" else None,
        }
    except Exception:
        return None


def _wl_load_gist_posts() -> dict[str, dict]:
    """Every wl/summaries/*.md file's RATINGS block. Looked at again when the directory's own mtime
    changes (a file was added, same as _wl_sig()), and then only new or changed files are read:
    reading all of them took 10 seconds, for whoever opened the board after a new summary."""
    global _wl_gists_cache, _wl_gist_files
    summaries_dir = _WL_ROOT / "summaries"
    try:
        mtime = summaries_dir.stat().st_mtime_ns
    except FileNotFoundError:
        mtime = None

    with _wl_gists_cache_lock:
        if _wl_gists_cache is not None and _wl_gists_cache[0] == mtime:
            return _wl_gists_cache[1]

        posts: dict[str, dict] = {}
        files: dict[str, tuple] = {}
        if summaries_dir.is_dir():
            with os.scandir(summaries_dir) as entries:
                for entry in entries:
                    name = entry.name
                    if not (name.endswith(".md") and "-" in name and entry.is_file()):
                        continue
                    try:
                        stat = entry.stat()
                        mark = (stat.st_mtime_ns, stat.st_size)
                        known = _wl_gist_files.get(name)
                        if known is None or known[0] != mark:
                            text = Path(entry.path).read_text(encoding="utf-8", errors="replace")
                            known = (mark, _wl_parse_gist_post(text))
                    except OSError:
                        continue
                    files[name] = known
                    if known[1] is not None:
                        posts[name[: -len(".md")].split("-", 1)[1]] = known[1]

        _wl_gist_files = files
        _wl_gists_cache = (mtime, posts)
        return posts


def _wl_index() -> dict[str, dict]:
    enriched = _WL_ROOT / "index_enriched.csv"
    return _wl_last_by_id(_wl_read_csv(enriched if enriched.exists() else _WL_ROOT / "index.csv"))


def _wl_sig() -> tuple:
    paths = (
        _WL_ROOT / "index_enriched.csv", _WL_ROOT / "index.csv", _WL_ROOT / "tiers.csv",
        _WL_RATINGS, _WL_EVALS, _WL_GIST_QUEUE, _WL_ROOT / "summaries", _WL_ROOT / "long", _WL_ROOT / "excerpts",
        _WL_ROOT / "ranks.json", _WL_LEFT,
        _WL_ROOT / "leaving.json", _WL_ROOT / "cleared.json", _WL_ROOT / "tags.json", _WL_ROOT / "saved.json",
        _WL_ROOT / "pages", _WL_ROOT / "tag-list.json", _WL_ROOT / "tag-icons.json", _WL_ROOT / "watch-whole.json",
        _WL_ROOT / "shelf.json",
    )
    sig = []
    for p in paths:
        try:
            sig.append((str(p), p.stat().st_mtime_ns))
        except FileNotFoundError:
            sig.append((str(p), None))
    return tuple(sig)


def _wl_build_payload() -> dict:
    tiers_path = _WL_ROOT / "tiers.csv"
    videos_by_id = _wl_index()
    tiers_by_id = _wl_last_by_id(_wl_read_csv(tiers_path))
    with _wl_ratings_lock:  # Windows can't replace a file while it is being read: a save would fail
        ratings = _wl_load_ratings()
    with _wl_evals_lock:
        evals = _wl_load_evals()
    gist_ids = _wl_dir_ids(_WL_ROOT / "summaries", ".md")
    long_min = {p.stem.split("-", 1)[1]: max(1, round(len(p.read_text(encoding="utf-8").split()) / 230))
                for p in (_WL_ROOT / "long").glob("*-*.md")}   # minutes to read the long version, at read_min's pace
    excerpt_ids = _wl_dir_ids(_WL_ROOT / "excerpts", ".txt")
    gist_posts = _wl_load_gist_posts()
    try:  # watch-the-whole-thing, for summaries written before the verdict said so: {video id: why}
        watch_whole = set(json.loads((_WL_ROOT / "watch-whole.json").read_text(encoding="utf-8")))
    except (FileNotFoundError, json.JSONDecodeError):
        watch_whole = set()
    queue_data = _wl_load_queue()
    queued_ids = {
        e.get("video_id") for e in queue_data.get("queue", [])
        if e.get("status") == "pending" and e.get("video_id")
    }
    try:  # a ranked video's grade comes from its places, in place of anything said by hand
        found = _wl_standings(ratings)
    except (OSError, ValueError, TypeError, AttributeError) as e:  # a damaged ranks.json must not take the board down
        print(f"ranking not available: {type(e).__name__}: {e}")
        found = {}
    ratings = ranks.graded(ratings, found)
    left = _wl_load_left()
    going, cleared, off_list = {}, {}, set(left)
    try:
        off_list |= saved.off_list(saved.load(_WL_ROOT))
        going = leaving.states(_WL_ROOT, ratings, off_list, evals)
        cleared = leaving.load(_WL_ROOT, "cleared.json")
    except (OSError, ValueError, KeyError) as e:  # a damaged side file must not take the board down
        print(f"leaving not available: {type(e).__name__}: {e}")
    tags, shelves = {}, {}
    try:
        tags = leaving.tags(_WL_ROOT)
        # tag-list.json {shelf: {tag: what it covers}}, by hand: the Topics tab needs the names
        shelves = {shelf: list(named) for shelf, named in leaving.load(_WL_ROOT, "tag-list.json").items()}
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f"topics not available: {type(e).__name__}: {e}")
    tag_icons = {}
    try:  # tag-icons.json {tag: {icon, svg}}, by hand: a damaged one costs the icons, not the topics
        tag_icons = {tag: str(icon["svg"]) for tag, icon in leaving.load(_WL_ROOT, "tag-icons.json").items()}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        print(f"topic icons not available: {type(e).__name__}: {e}")
    shelf_life = {}
    try:  # shelf.json: how soon each goes out of date (gist_write.shelve)
        shelf_life = dict(leaving.load(_WL_ROOT, "shelf.json"))
    except (OSError, ValueError, TypeError) as e:
        print(f"shelf life not available: {type(e).__name__}: {e}")

    videos = []
    by_status: dict[str, int] = {}
    by_grade: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    rated = 0
    watched_total = 0
    gisted = 0
    evaluated = 0
    backfill = 0
    queued_count = 0

    for vid, row in videos_by_id.items():
        status = row.get("status") or ""
        by_status[status] = by_status.get(status, 0) + 1

        # tiers.csv: video_id,grade,mode,score,reason,pitch,confidence - the agent verdict.
        agent_row = tiers_by_id.get(vid) or {}
        grade = (agent_row.get("grade") or "").strip() or None
        mode = (agent_row.get("mode") or "").strip() or None
        if grade:
            by_grade[grade] = by_grade.get(grade, 0) + 1
        if mode:
            by_mode[mode] = by_mode.get(mode, 0) + 1

        rating_entry = ratings.get(vid) or {}
        rating = rating_entry.get("rating") or None
        user_mode = rating_entry.get("mode") or None
        stage = rating_entry.get("stage") or None
        watched = rating_entry.get("watched") is True
        # user_score is stored as a real JSON number (not a CSV string), so it
        # comes back from ratings.json already numeric - no parsing needed.
        user_score = rating_entry.get("user_score")
        if not isinstance(user_score, (int, float)):
            user_score = None
        if rating:
            rated += 1
        if watched:
            watched_total += 1

        has_gist = vid in gist_ids
        if has_gist:
            gisted += 1

        eval_entry = evals.get(vid) or {}
        eval_obj = {field: eval_entry.get(field) for field in _WL_EVAL_EDITABLE_FIELDS}
        if any(f in eval_entry for f in _WL_EVAL_CONTENT_FIELDS):
            evaluated += 1
            # Backfill (increment 16 item 4): a real eval exists from before
            # consumed_via existed - a temporary pill lists these until each
            # one is re-saved through the dual-save flow.
            if not eval_entry.get("consumed_via"):
                backfill += 1

        is_queued = vid in queued_ids
        if is_queued:
            queued_count += 1

        duration_s = _wl_parse_int(row.get("duration_s"))
        words = _wl_parse_int(row.get("words"))
        wpm = None
        if words and words > 0 and duration_s and duration_s > 0:
            wpm = round(words / (duration_s / 60), 1)

        # Time-saved stat, part 2 (increment 22 item 3): read_min came from
        # _wl_parse_gist_post (cached, no duration_s in scope there);
        # saved_min is finished here, on a COPY - never mutating the shared
        # gist_posts cache dict in place, since it's reused across every
        # request until the summaries dir's mtime changes.
        post_for_vid = gist_posts.get(vid)
        if post_for_vid is not None:
            post_for_vid = dict(post_for_vid)
            read_min = post_for_vid.get("read_min")
            # All of it or nothing: the summary stays, no stretch stands for the video (owner, 2026-12-24).
            if vid in watch_whole:
                post_for_vid["watch_whole"] = True
            if post_for_vid.get("watch_whole"):
                # What it said under another verdict argues against this one.
                if post_for_vid.get("watch_need") != "essential":
                    post_for_vid["verdict_note"] = None
                if post_for_vid.get("watch_need") == "unnecessary":
                    post_for_vid["watch_why"] = ""
                post_for_vid["watch_need"], post_for_vid["mode"] = "essential", "watch"
            post_for_vid["watch_parts"] = (
                clean_parts(post_for_vid.get("watch_parts"), duration_s)[0]
                if post_for_vid.get("watch_need") in ("adds", "essential")  # else nothing to see
                and not post_for_vid.get("watch_whole") else []
            )
            post_for_vid["saved_min"] = (
                max(0, round(duration_s / 60) - read_min)
                if read_min is not None and duration_s and duration_s > 0
                else None
            )

        videos.append({
            "rank": _wl_parse_int(row.get("wl_rank")) or 0,
            "id": vid,
            "title": row.get("title") or "",
            "channel": row.get("channel") or "",
            "upload_date": row.get("upload_date") or "",
            "inferred_added": row.get("inferred_added") or "",
            "sought_out": row.get("sought_out") or "",
            "duration_s": duration_s,
            "words": words,
            "wpm": wpm,
            "status": status,
            # "removed" (owner took it off Watch Later) | "gone" (private/deleted) | None
            "left": left.get(vid),
            # on its way off YouTube's list (leaving.py): "staged" | "confirmed" | "kept" | "removed" | None
            "leaving": going.get(vid),
            "on_list": vid not in off_list and going.get(vid) != "removed",
            "tags": tags.get(vid, []),
            "shelf": shelf_life.get(vid),
            "hints": row.get("hints") or "",
            # agent verdict (tiers.csv), None until tiering has run for this video
            "grade": grade,
            "mode": mode,
            "score": _wl_parse_int(agent_row.get("score")),
            "reason": agent_row.get("reason") or "",
            "pitch": agent_row.get("pitch") or "",
            "confidence": _wl_parse_float(agent_row.get("confidence")),
            # user overrides (ratings.json) - effective grade/mode = these else the agent's
            "rating": rating,
            # the guess they made before reading, once a verdict has replaced it
            "pre_rating": rating_entry.get("pre_rating") or None,
            "user_mode": user_mode,
            "stage": stage,
            "watched": watched,
            "dropped": rating_entry.get("dropped") is True,
            "user_score": user_score,
            "has_gist": has_gist,
            "long_min": long_min.get(vid),
            "has_excerpt": vid in excerpt_ids,
            # gist evaluation (evals.json) - always a full {5 keys} object, null
            # sub-fields when unset, so the client never has to null-check v.eval
            # itself before drilling into a field.
            "eval": eval_obj,
            # post-gist verdict, parsed from the gist's own RATINGS json block
            # (wl/summaries/*.md) - None until gisted, or if the file failed to
            # parse. Prefer this over the pre-gist tiers.csv verdict wherever a
            # gist exists (see wl.html's agentGrade/agentScore). post_for_vid
            # is gist_posts[vid] plus this video's own saved_min merged in
            # (see above) - never the raw cached dict.
            "post": post_for_vid,
            # true only while a PENDING entry for this id exists in
            # wl/gist-queue.json (done/skipped entries don't count).
            "queued": is_queued,
            # its place in your ranking ({score, pos, of, grade}), None until it has been compared; the grade is
            # None until it has had its rounds (ranks.py). An extension older than 1.6 looks for "overall".
            "place": found.get(vid),
        })

    videos.sort(key=lambda v: v["rank"])
    counts = {
        "total": len(videos), "by_status": by_status, "rated": rated, "watched": watched_total,
        "gists": gisted, "evaluated": evaluated, "backfill": backfill, "queued": queued_count,
    }
    if tiers_path.exists():
        # Agent-value breakdowns only - once tiers.csv exists, even a mid-sweep partial file.
        counts["by_grade"] = by_grade
        counts["by_mode"] = by_mode
    return {"ok": True, "videos": videos, "counts": counts, "cleared": cleared, "shelves": shelves, "tag_icons": tag_icons,
            "public_host": config.public_host(),
            "pages": sorted(p.stem for p in (_WL_ROOT / "pages").glob("*.json"))}


def _wl_payload() -> dict:
    global _wl_cache
    sig = _wl_sig()
    with _wl_cache_lock:
        if _wl_cache is not None and _wl_cache[0] == sig:
            return _wl_cache[1]
        payload = _wl_build_payload()
        _wl_cache = (sig, payload)
        return payload


class _WlRateBody(BaseModel):
    video_id: str
    rating: str | None = None
    mode: str | None = None
    stage: str | None = None
    watched: bool | None = None
    dropped: bool | None = None  # "Not for me": hidden, not watched, says nothing about the grade
    user_score: float | None = None


class _WlEvalBody(BaseModel):
    video_id: str
    # enjoyment/interest/utility: nothing writes them since ranking replaced
    # hand scores (ranks.py); older entries stay readable, fractions included.
    enjoyment: float | None = None
    interest: float | None = None
    utility: float | None = None
    watch_need: str | None = None
    note: str | None = None
    # watched:true is the Finish button; saving an eval alone never marks it done.
    # Sent in the SAME request as the eval fields (one round trip, two stores
    # updated together) rather than a follow-up /api/wl/rate call.
    # Set-only by design - only True does anything below; this endpoint never
    # CLEARS watched (that stays the scorecard's separate "mark consumed"
    # toggle's job, via the existing /api/wl/rate watched field).
    watched: bool | None = None
    # consumed_via (increment 16): "watched"|"gisted"|"both"|None - null clears (used
    # by nothing today, but symmetric with every other editable field here).
    consumed_via: str | None = None


class _WlQueueBody(BaseModel):
    video_id: str
    queued: bool | None  # required (no default) - true or explicit null, never omitted


class _WlShownBody(BaseModel):
    passed: list[str] = []
    opened: str | None = None
    shuffle: bool = False


class _WlLeavingBody(BaseModel):
    ids: list[str]
    state: str | None   # required: confirmed, kept, or an explicit null (no answer)


class _WlLeftBody(BaseModel):
    id: str


class _WlClearBody(BaseModel):
    topic: str
    answer: str | None  # all, best, none, or an explicit null to take it back
    ids: list[str] = []  # the videos it hides, or brings back


class _WlRankBody(BaseModel, extra="forbid"):   # a page from before the one question names an axis: not an answer to this one
    key: str                                # the page's own name for this answer: a second send is refused
    tiers: list[list[str]] | None = None
    video_id: str | None = None
    above: str | None = None
    below: str | None = None
    level: str | None = None
    again: bool = False


class _WlUnrankBody(BaseModel, extra="forbid"):
    key: str


@app.get("/wl")
def wl_page(request: Request):
    return _page(request, "wl.html")


@app.get("/api/wl/list")
def wl_list(request: Request):
    """3.5 MB: encoded once for each version, and not sent to a page that says it has this one (If-None-Match).
    no-store because the page keeps its own copy (wl.html, keepList)."""
    global _wl_body
    payload = _wl_payload()
    with _wl_body_lock:
        if _wl_body is None or _wl_body[0] is not payload:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
            _wl_body = (payload, body, f'"{hashlib.sha256(body).hexdigest()[:32]}"')
        _, body, tag = _wl_body
    headers = {"ETag": tag, "Cache-Control": "no-store"}
    if request.headers.get("if-none-match", "").removeprefix("W/") == tag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@app.on_event("startup")
def _warm_list():
    """The first read of every summary takes 10 seconds or more: not while someone waits."""
    threading.Thread(target=_wl_payload, daemon=True).start()


@app.on_event("startup")
def _warm_search():
    search.warm(_WL_ROOT)


@app.on_event("startup")
def _finish_saves():
    if not data.using_examples(_WL_ROOT):
        saved.then = _summarize_saved   # a shared link gets its summary as soon as the transcript is in
        try:
            saved.start(_WL_ROOT)
        except (OSError, ValueError, KeyError) as e:  # a damaged saved.json must not keep the board down
            print(f"saved videos not picked up: {type(e).__name__}: {e}")


def _summarize_saved(root: Path, vid: str) -> None:
    entry = _wl_load_ratings().get(vid) or {}
    if saved.load(root)["videos"].get(vid, {}).get("pasted") or not (entry.get("dropped") or entry.get("watched")):
        summarize.queue(root, vid)


@app.get("/api/wl/save", response_class=PlainTextResponse)
def wl_save(url: str = ""):
    """Put a video on the list from a phone's share button. Answers in words, for a notification.

    A GET, so the Shortcut is one plain action; `guard` still turns away other websites."""
    def say(text: str, status: int = 200):
        return PlainTextResponse(text, status_code=status, headers={"Cache-Control": "no-store"})

    if data.using_examples(_WL_ROOT):
        return say("Not saved: this is the sample list. Run `python -m rundown init` first.", 409)
    try:
        vid = parse_video_id(url)
    except ValueError:
        return say("Not saved: that isn't a link to a YouTube video.", 400)
    known = next((v for v in _wl_payload()["videos"] if v["id"] == vid), None)
    if known:
        where = ("under Done" if known["watched"] else
                 "marked Not for me" if known["dropped"] else "on your list")
        return say(f"Already {where}: {known['title'] or vid}")
    try:
        title = saved.add(_WL_ROOT, vid)
    except Exception as e:  # noqa: BLE001 - the phone must hear that it didn't work
        print(f"save {vid}: {type(e).__name__}: {e}")
        return say("Not saved: Rundown couldn't write its list. Try again.", 500)
    return say(f"Saved: {title}" if title else "Saved. The title comes with the transcript.")


class _WlSyncBody(BaseModel):
    ids: list[str] = []
    end: bool = False
    error: str = ""
    throttled: bool = False


@app.post("/api/wl/sync/due")
def wl_sync_due():
    """The extension asks before it reads YouTube's list (wlsync.py)."""
    due = wlsync.due(_WL_ROOT)
    return {"ok": True, "due": due, "catch_up": due and automark.wants_catch_up(_WL_ROOT)}


@app.post("/api/wl/sync")
def wl_sync(body: _WlSyncBody):
    """What the extension read off Watch Later, or why it couldn't."""
    if body.error:
        wlsync.fail(_WL_ROOT, body.error, quiet=body.throttled)
        return {"ok": True}
    if not body.ids or len(body.ids) > 6000 or not all(_WL_VIDEO_ID_RE.match(v) for v in body.ids):
        wlsync.fail(_WL_ROOT, "what was read off the list isn't video ids")
        return JSONResponse({"ok": False, "error": "bad_ids", "message": "not a list of video ids"}, status_code=400)
    return wlsync.take(_WL_ROOT, body.ids, body.end)


@app.get("/api/wl/sync")
def wl_sync_state():
    said = wlsync.report(_WL_ROOT)
    lost = len(ytwatched.failed(_WL_ROOT, *_wl_marks()))
    if lost and not said.get("problem"):
        said["problem"] = f"YouTube didn't take {lost} you read (is your watch history paused?)"
    return {"ok": True, **said}


def _wl_marks() -> tuple[dict, dict]:
    with _wl_ratings_lock:
        ratings = _wl_load_ratings()
    with _wl_evals_lock:
        return ratings, _wl_load_evals()


class _WlYoutubeBody(BaseModel):
    ids: list[str] = []


@app.post("/api/wl/youtube/next")
def wl_youtube_next():
    """What the extension should now tell YouTube was watched (ytwatched.py). None while YouTube is being left alone."""
    if wlsync.quiet(_WL_ROOT):
        return {"ok": True, "ids": []}
    return {"ok": True, "ids": ytwatched.take(_WL_ROOT, *_wl_marks())}


@app.post("/api/wl/youtube/done")
def wl_youtube_done(body: _WlYoutubeBody):
    """The extension: these are in the watch history."""
    ytwatched.done(_WL_ROOT, body.ids)
    return {"ok": True}


def _wl_auto_mark(seen: dict[str, str]) -> list[str]:
    """{id: "watched"|"gisted"}: finished, for each video nothing was ever said about (automark.py).
    Returns those marked."""
    index = _wl_index()
    now = datetime.now().isoformat(timespec="seconds")
    with _wl_ratings_lock:
        never = automark.load(_WL_ROOT)["videos"]
        ratings = _wl_load_ratings()
        marked = {v: via for v, via in seen.items() if v in index and v not in never
                  and "watched" not in ratings.get(v, {}) and not ratings.get(v, {}).get("dropped")}
        if not marked:
            return []
        for v in marked:
            ratings[v] = {**ratings.get(v, {}), "watched": True, "rated_at": now}
        _wl_write_ratings(ratings)
        with _wl_evals_lock:
            evals = _wl_load_evals()
            put = {v: via for v, via in marked.items() if not evals.get(v, {}).get("consumed_via")}
            for v, via in put.items():
                evals[v] = {**evals.get(v, {}), "consumed_via": via, "evaluated_at": now}
            _wl_write_evals(evals)
        automark.note(_WL_ROOT, {v: put.get(v) for v in marked})
    for v in marked:
        _note_event(v, "finished")
        _wl_void_remove(v)
    return list(marked)


def _wl_unfill(vid: str, was: str | None) -> None:
    """The owner took "watched" off: a "how" that was filled in with it goes too."""
    with _wl_evals_lock:
        evals = _wl_load_evals()
        if was and evals.get(vid, {}).get("consumed_via") == was:
            del evals[vid]["consumed_via"]
            if not any(f in evals[vid] for f in _WL_EVAL_EDITABLE_FIELDS):
                del evals[vid]
            _wl_write_evals(evals)


class _WlAutoBody(BaseModel):
    seen: dict[str, str]


@app.post("/api/wl/auto")
def wl_auto(body: _WlAutoBody):
    """The board or the extension saw a summary read to its end; scripts/auto_mark.py, the catch-up."""
    if not all(_WL_VIDEO_ID_RE.match(v) and via in ("watched", "gisted") for v, via in body.seen.items()):
        return JSONResponse({"ok": False, "error": "bad_body", "message": "seen: {video id: watched or gisted}"},
                            status_code=400)
    return {"ok": True, "marked": _wl_auto_mark(body.seen)}


class _WlWatchedBody(BaseModel):
    rows: list[tuple[str, int]]   # (video id, per cent played)
    end: bool = False
    catch_up: bool = False        # rows are the whole of Watch Later, not the history


@app.post("/api/wl/sync/watched")
def wl_sync_watched(body: _WlWatchedBody):
    """What the extension read of how far each video was played."""
    if len(body.rows) > 20000 or not all(_WL_VIDEO_ID_RE.match(v) for v, _ in body.rows):
        return JSONResponse({"ok": False, "error": "bad_rows", "message": "not a list of videos"}, status_code=400)
    if body.catch_up:
        automark.catch_up(_WL_ROOT, body.rows)
        wlsync.settled(_WL_ROOT)
        return {"ok": True, "more": False}
    ytwatched.done(_WL_ROOT, [v for v, percent in body.rows if percent >= automark.WATCHED])
    found = automark.history(_WL_ROOT, body.rows, body.end)
    if found is None:
        return {"ok": True, "more": True}
    if not automark.wants_catch_up(_WL_ROOT):
        wlsync.settled(_WL_ROOT)
    return {"ok": True, "more": False, "marked": _wl_auto_mark(found)}


@app.get("/api/wl/leaving/next")
def wl_leaving_next():
    """The videos the extension may take off Watch Later: those the owner finished and graded, or said Remove for. It asks again
    after each one, so a "Don't remove" counts up to its turn. None while YouTube is being left alone."""
    going = [] if wlsync.quiet(_WL_ROOT) else [v["id"] for v in _wl_payload()["videos"] if v["leaving"] == "confirmed"]
    return {"ok": True, "ids": going}


@app.post("/api/wl/leaving/done")
def wl_leaving_done(body: _WlLeftBody):
    """The extension: YouTube says this one is off the list."""
    if not any(v["id"] == body.id and v["leaving"] == "confirmed" for v in _wl_payload()["videos"]):
        return JSONResponse({"ok": False, "error": "not_confirmed", "message": "that video wasn't to be removed"},
                            status_code=409)
    leaving.decide(_WL_ROOT, [body.id], "removed")
    return {"ok": True}


class _WlRunBody(BaseModel):
    url: str
    strategy: str = "auto"


def _run_says(vid: str, state: str, message: str = "", index: dict | None = None) -> dict:
    """`again`: it didn't work, and saved.py tries again by itself."""
    row = (index or _wl_index()).get(vid) or {}
    again = state in ("failed", "none") and saved.owed(_WL_ROOT, vid)
    if again:
        state, message = "failed", "No transcript yet. Rundown tries again by itself over the next day."
    return {"ok": True, "id": vid, "state": state, "message": message, "again": again, "title": row.get("title") or "",
            "transcript": row.get("status") == "ok" and bool(row.get("transcript_file"))}


def _fetch_for_summary(vid: str, strategy: str) -> str:
    """Transcript into wl/. Returns why there will be no summary, or ""."""
    fetched = _do_extract(vid, strategy, "en")
    if isinstance(fetched, JSONResponse):
        said = json.loads(fetched.body)
        if _classify(said.get("notes") or []) == "no_captions":
            saved.later(_WL_ROOT, vid)
            row = _wl_index().get(vid) or {}   # ok: one of the later tries got it meanwhile
            return summarize.why_not(_WL_ROOT, row) if row.get("status") == "ok" else "It has no captions."
        return " ".join(["No transcript.", *(said.get("notes") or [said["message"]])[-1:]])
    saved.keep(_WL_ROOT, fetched)
    return summarize.why_not(_WL_ROOT, _wl_index().get(vid) or {})


@app.post("/api/wl/run")
def wl_run(body: _WlRunBody):
    """A pasted link, end to end. Always answers at once, the work goes on behind it; GET says how it went."""
    try:
        vid = parse_video_id(body.url)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": "bad_url", "message": str(e)}, status_code=400)
    state, _ = summarize.state(_WL_ROOT, vid)
    if state in ("done", "writing", "fetching"):
        return _run_says(vid, state)
    row = _wl_index().get(vid) or {}
    if row.get("status") != "ok" or not row.get("transcript_file"):
        summarize.ask(_WL_ROOT, vid, lambda: _fetch_for_summary(vid, body.strategy))
        return _run_says(vid, "fetching")
    why = summarize.why_not(_WL_ROOT, row)
    if why:
        return _run_says(vid, "failed", why)
    summarize.queue(_WL_ROOT, vid)
    return _run_says(vid, "writing")


@app.get("/api/wl/run")
def wl_run_state(id: list[str] = Query()):
    """How the asked-for videos are doing, all in one call: one each would run into the rate limit."""
    if not all(_WL_VIDEO_ID_RE.match(vid) for vid in id):
        return JSONResponse({"ok": False, "error": "bad_id", "message": "not a video id"}, status_code=400)
    index = _wl_index()
    return {"ok": True, "jobs": [
        _run_says(vid, *summarize.state(_WL_ROOT, vid), index=index) for vid in id]}


def _note_event(vid: str, what: str | None, instead_of: set[str] = frozenset()) -> None:
    try:
        shown.log(_WL_ROOT, vid, what, instead_of=instead_of)
    except OSError as e:  # the save itself went through
        print(f"event not kept: {e}")


@app.post("/api/wl/rate")
def wl_rate(body: _WlRateBody):
    vid = body.video_id or ""
    if not _WL_VIDEO_ID_RE.match(vid):
        return JSONResponse(
            {"ok": False, "error": "bad_id", "message": "video_id must be an 11-char id"},
            status_code=400,
        )

    # All editable fields are Optional with a None default, so "omitted" and "sent
    # as null" are indistinguishable via attribute access alone - model_fields_set
    # tells us which keys the client actually sent, null or not.
    fields_set = body.model_fields_set
    present = {f for f in _WL_EDITABLE_FIELDS if f in fields_set}
    if not present:
        return JSONResponse(
            {"ok": False, "error": "bad_body",
             "message": "at least one of rating/mode/stage/watched/dropped/user_score must be present"},
            status_code=400,
        )
    if "rating" in present and body.rating is not None and body.rating not in _WL_RATING_LETTERS:
        return JSONResponse(
            {"ok": False, "error": "bad_rating", "message": "rating must be S/A/B/C/D or null"},
            status_code=400,
        )
    if "mode" in present and body.mode is not None and body.mode not in _WL_MODE_VALUES:
        return JSONResponse(
            {"ok": False, "error": "bad_mode", "message": "mode must be watch/gist or null"},
            status_code=400,
        )
    if "stage" in present and body.stage is not None and body.stage not in _WL_STAGE_VALUES:
        return JSONResponse(
            {"ok": False, "error": "bad_stage", "message": "stage must be pre/post or null"},
            status_code=400,
        )
    if "user_score" in present and body.user_score is not None and not (0 <= body.user_score <= 100):
        return JSONResponse(
            {"ok": False, "error": "bad_user_score",
             "message": "user_score must be a number 0-100 or null"},
            status_code=400,
        )
    # watched and dropped are typed bool | None on the model itself, so pydantic already rejects
    # non-boolean JSON values (422) before this handler ever runs.

    if vid not in _wl_index():  # not the payload: the save before this one made that stale, and it is slow to build
        return JSONResponse(
            {"ok": False, "error": "not_found", "message": "video_id not in the index"},
            status_code=404,
        )

    with _wl_ratings_lock:
        # Re-read right before merging - production may be writing this file
        # concurrently (this is a live, in-use board), so last-writer-wins on a
        # fresh read is what keeps concurrent edits from clobbering each other's
        # unrelated fields.
        ratings = _wl_load_ratings()
        entry = dict(ratings.get(vid) or {})
        was_watched = bool(entry.get("watched"))
        # A mark that came by itself may not be on the page yet: "Not for me" pressed there wins over it.
        overruled = bool("dropped" in present and body.dropped and was_watched and automark.is_auto(_WL_ROOT, vid))
        if overruled:
            entry.pop("watched")
        # A guess made before reading is calibration data (see watch-later.md):
        # a verdict takes its place on the board but never erases it.
        if ("rating" in present and body.stage == "post" and entry.get("rating")
                and entry.get("stage") != "post" and "pre_rating" not in entry):
            entry["pre_rating"] = entry["rating"]
            if entry.get("user_score") is not None:
                entry["pre_user_score"] = entry["user_score"]
        for field in present:
            _wl_set_or_clear(entry, field, getattr(body, field))
        if entry.get("watched"):
            entry.pop("dropped", None)  # a stale tab can send either; finished wins
        unticked = overruled or (was_watched and "watched" in present and not body.watched)
        if unticked:   # under this lock, so no read already on its way can mark it again
            filled = automark.note(_WL_ROOT, {vid: None}, auto=False)[vid].get("via")
        if any(f in entry for f in _WL_EDITABLE_FIELDS + ("pre_rating",)):
            entry["rated_at"] = datetime.now().isoformat(timespec="seconds")
            ratings[vid] = entry
        else:
            ratings.pop(vid, None)
        _wl_write_ratings(ratings)
    if not entry.get("watched") and not entry.get("dropped"):
        leaving.unmarked(_WL_ROOT, [vid])
    _wl_void_remove(vid)
    # What "For you" learns from. The tick on a card (watched, nothing else) says nothing about wanting more.
    if "rating" in present and body.stage == "post":
        _note_event(vid, body.rating, instead_of=_WL_RATING_LETTERS)
    if unticked or ("watched" in present and not body.watched):
        _note_event(vid, None, instead_of={"finished"})
    if unticked:
        _wl_unfill(vid, filled)
    if "dropped" in present:
        _note_event(vid, "dropped" if body.dropped else None, instead_of={"dropped"})

    return {"ok": True, "rated": len(ratings)}


def _wl_void_remove(vid: str) -> None:
    """After a mark or a score changed: see leaving.void."""
    with _wl_ratings_lock:
        ratings = _wl_load_ratings()
    with _wl_evals_lock:
        e = _wl_load_evals().get(vid) or {}
    try:
        r = ranks.graded(ratings, _wl_standings(ratings)).get(vid) or {}
    except (OSError, ValueError, TypeError, AttributeError) as err:  # the save before this has gone through
        print(f"ranking not available: {type(err).__name__}: {err}")
        return   # reviewed or not is unknown; leaving.states asks again on every read anyway
    leaving.void(_WL_ROOT, vid, r, e)


@app.post("/api/wl/eval")
def wl_eval(body: _WlEvalBody):
    """Evaluate a gist (not the video): enjoyment/interest/utility are 1-5 star
    ratings, watch_need says whether the gist alone was enough, note is free
    text. Same shape/validation/atomic-write pattern as /api/wl/rate, just a
    separate store (wl/evals.json) since it's a conceptually different judgment
    - "was the gist good" rather than "how should this video be treated"."""
    vid = body.video_id or ""
    if not _WL_VIDEO_ID_RE.match(vid):
        return JSONResponse(
            {"ok": False, "error": "bad_id", "message": "video_id must be an 11-char id"},
            status_code=400,
        )

    fields_set = body.model_fields_set
    present = {f for f in _WL_EVAL_EDITABLE_FIELDS if f in fields_set}
    if not present:
        return JSONResponse(
            {"ok": False, "error": "bad_body",
             "message": "at least one of enjoyment/interest/utility/watch_need/note/consumed_via must be present"},
            status_code=400,
        )
    for field in _WL_EVAL_STAR_FIELDS:
        if field in present:
            val = getattr(body, field)
            if val is not None and not (1.0 <= val <= 5.0):
                return JSONResponse(
                    {"ok": False, "error": "bad_" + field, "message": field + " must be 1.0-5.0 or null"},
                    status_code=400,
                )
    if "watch_need" in present and body.watch_need is not None and body.watch_need not in _WL_WATCH_NEED_VALUES:
        return JSONResponse(
            {"ok": False, "error": "bad_watch_need",
             "message": "watch_need must be gist-was-enough/watch-added/watch-essential or null"},
            status_code=400,
        )
    if "note" in present and body.note is not None and len(body.note) > 500:
        return JSONResponse(
            {"ok": False, "error": "bad_note", "message": "note must be 500 characters or fewer"},
            status_code=400,
        )
    if "consumed_via" in present and body.consumed_via is not None and body.consumed_via not in _WL_CONSUMED_VIA_VALUES:
        return JSONResponse(
            {"ok": False, "error": "bad_consumed_via", "message": "consumed_via must be watched/gisted/both or null"},
            status_code=400,
        )

    if vid not in _wl_index():  # not the payload: the save before this one made that stale, and it is slow to build
        return JSONResponse(
            {"ok": False, "error": "not_found", "message": "video_id not in the index"},
            status_code=404,
        )

    with _wl_evals_lock:
        # Re-read right before merging, same reasoning as /api/wl/rate: this
        # store can be written concurrently too.
        evals = _wl_load_evals()
        entry = dict(evals.get(vid) or {})
        for field in present:
            _wl_set_or_clear(entry, field, getattr(body, field))
        if any(f in entry for f in _WL_EVAL_EDITABLE_FIELDS):
            entry["evaluated_at"] = datetime.now().isoformat(timespec="seconds")
            evals[vid] = entry
        else:
            evals.pop(vid, None)
        _wl_write_evals(evals)

    # Only watched:true (the Finish button) marks it done, never a score or a grade (owner, 2026-12-24).
    # Mirrors /api/wl/rate's own merge pattern (re-read under
    # lock right before merging, since production may write ratings.json
    # concurrently) but inline here so the client's one eval-save request
    # updates both stores.
    if "watched" in fields_set and body.watched is True:
        _note_event(vid, "finished", instead_of={"finished"})  # once, even if a mark by scroll crossed this Finish
        with _wl_ratings_lock:
            ratings = _wl_load_ratings()
            entry = dict(ratings.get(vid) or {})
            _wl_set_or_clear(entry, "watched", True)
            entry.pop("dropped", None)
            # stage says when the RATING was given: finishing a video doesn't turn
            # an earlier guess into a verdict.
            if not entry.get("rating"):
                entry["stage"] = "post"
            entry["rated_at"] = datetime.now().isoformat(timespec="seconds")
            ratings[vid] = entry
            _wl_write_ratings(ratings)
    _wl_void_remove(vid)

    return {"ok": True, "evaluated": len(evals)}


@app.post("/api/wl/queue")
def wl_queue(body: _WlQueueBody):
    """Maintains wl/gist-queue.json, same schema scripts/gist_queue.py uses
    (a top-level {queue: [...], done: [...], skipped: [...]} dict; queue is an
    ordered list of {video_id,title,added_by,status,...} entries, front =
    index 0). queued:true inserts a user-added pending entry at the front (no
    dupes, matching gist_queue.py's own "add" command); queued:null removes
    that video's PENDING entry only - done/skipped entries are never touched."""
    vid = body.video_id or ""
    if not _WL_VIDEO_ID_RE.match(vid):
        return JSONResponse(
            {"ok": False, "error": "bad_id", "message": "video_id must be an 11-char id"},
            status_code=400,
        )
    if body.queued not in (True, None):
        return JSONResponse(
            {"ok": False, "error": "bad_queued", "message": "queued must be true or null"},
            status_code=400,
        )

    videos_by_id = _wl_index()
    if vid not in videos_by_id:
        return JSONResponse(
            {"ok": False, "error": "not_found", "message": "video_id not in the index"},
            status_code=404,
        )

    with _wl_queue_lock:
        # Re-read right before merging - same reasoning as ratings/evals: this
        # is a live, in-use queue (curation + scripts/gist_queue.py may write
        # it concurrently), so a fresh read here keeps the race window tight.
        data = _wl_load_queue()
        queue = data["queue"]
        if body.queued:
            if not any(e.get("video_id") == vid for e in queue):
                queue.insert(0, {
                    "video_id": vid,
                    "title": videos_by_id[vid].get("title") or "",
                    "added_by": "user",
                    "status": "pending",
                    "added_at": datetime.now().isoformat(timespec="seconds"),
                })
        else:
            data["queue"] = [
                e for e in queue
                if not (e.get("video_id") == vid and e.get("status") == "pending")
            ]
        _wl_write_queue(data)

    pending_count = sum(1 for e in data["queue"] if e.get("status") == "pending")
    return {"ok": True, "queued": pending_count}


def _wl_standings(ratings: dict) -> dict:
    """Where each finished video stands in your ranking."""
    return ranks.standings(ranks.load(_WL_ROOT), ranks.eligible(ratings, _wl_index()))


def _wl_rankable() -> tuple[dict, set[str]]:
    with _wl_ratings_lock:
        ratings = _wl_load_ratings()
    return ratings, ranks.eligible(ratings, _wl_index())


@app.get("/api/wl/rank/next")
def wl_rank_next(want: str | None = None, skip: list[str] = Query([])):
    ratings, ids = _wl_rankable()
    saved = ranks.load(_WL_ROOT)
    return {"ok": True, "ask": ranks.next_ask(saved, ids, want=want, skip=set(skip)),
            "left": ranks.rounds_left(saved, ids), "standings": ranks.standings(saved, ids)}


@app.post("/api/wl/rank")
def wl_rank(body: _WlRankBody):
    """Keep one answer: a round (`tiers`, best first), or one video placed (`video_id`, level with `level`, or
    between `above` and `below`). Answers with where every ranked video now stands."""
    ratings, ids = _wl_rankable()
    if not body.key or (body.tiers is None) == (body.video_id is None):
        return JSONResponse({"ok": False, "error": "bad_body", "message": "a key, and tiers or a video"},
                            status_code=400)
    try:
        if body.tiers is not None:
            ranks.record_round(_WL_ROOT, body.key, body.tiers, ids)
        else:
            ranks.place(_WL_ROOT, body.key, body.video_id, ids, above=body.above, below=body.below,
                        level=body.level, again=body.again)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": "conflict", "message": str(e)}, status_code=409)
    return {"ok": True, "standings": _wl_standings(ratings)}


@app.post("/api/wl/unrank")
def wl_unrank(body: _WlUnrankBody):
    ranks.undo(_WL_ROOT, body.key)
    ratings, ids = _wl_rankable()
    for vid in ids & set(leaving.load(_WL_ROOT)):   # one that lost its place may have been said "Remove" for
        _wl_void_remove(vid)
    return {"ok": True, "standings": _wl_standings(ratings)}


def _wl_text_file(vid: str, dir_path: Path, suffix: str):
    if not _WL_VIDEO_ID_RE.match(vid or ""):
        return JSONResponse({"ok": False, "error": "bad_id"}, status_code=400)
    matches = sorted(dir_path.glob(f"*-{vid}{suffix}")) if dir_path.is_dir() else []
    if not matches:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    return PlainTextResponse(matches[0].read_text(encoding="utf-8", errors="replace"))


class _WlOpinionBody(BaseModel):
    video_id: str


def _wl_opinion(vid: str, act) -> dict | JSONResponse:
    if not _WL_VIDEO_ID_RE.match(vid or ""):
        return JSONResponse({"ok": False, "error": "bad_id", "message": "not a video id"}, status_code=400)
    return {"ok": True, **act(_WL_ROOT, vid)}


@app.get("/api/wl/opinion")
def wl_opinion(id: str):
    return _wl_opinion(id, opinions.state)


@app.post("/api/wl/opinion")
def wl_ask_opinion(body: _WlOpinionBody):
    return _wl_opinion(body.video_id, opinions.ask)


class _WlListenBody(BaseModel):
    video_id: str
    long: bool = False
    voice: str = ""   # one of wl/voice.json's; anything else is the usual one


def _wl_listen(vid: str, long: bool, voice: str, act) -> dict | JSONResponse:
    if not _WL_VIDEO_ID_RE.match(vid or ""):
        return JSONResponse({"ok": False, "error": "bad_id", "message": "not a video id"}, status_code=400)
    return {"ok": True, **act(_WL_ROOT, vid, long, voice)}


@app.get("/api/wl/listen")
def wl_listen(id: str, long: bool = False, voice: str = ""):
    return _wl_listen(id, long, voice, listen.state)


@app.post("/api/wl/listen")
def wl_ask_listen(body: _WlListenBody):
    return _wl_listen(body.video_id, body.long, body.voice, listen.ask)


@app.get("/api/wl/audio")
def wl_audio(id: str, long: bool = False, voice: str = ""):
    made = listen.fresh(_WL_ROOT, id, long, listen.voice(_WL_ROOT, voice)) if _WL_VIDEO_ID_RE.match(id or "") else None
    if not made:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    return FileResponse(made, media_type="audio/mpeg", headers={"Cache-Control": "no-cache"})   # answers ranges: phones seek


@app.get("/api/wl/gist")
def wl_gist(id: str):
    return _wl_text_file(id, _WL_ROOT / "summaries", ".md")


@app.get("/api/wl/long")
def wl_long(id: str):
    return _wl_text_file(id, _WL_ROOT / "long", ".md")


@app.get("/api/wl/video")
def wl_video(id: str):
    """One video as the board has it, and its summary: for the browser extension (extension/)."""
    gist = wl_gist(id)
    listed = _wl_payload()
    video = next((v for v in listed["videos"] if v["id"] == id), None)
    if gist.status_code != 200 or not video:
        return JSONResponse({"ok": False, "error": "not_found", "message": "There is no summary for this one."}, status_code=404)
    icons = listed.get("tag_icons", {})   # only this video's: the board has all of them from the list
    return {"ok": True, "video": video, "gist": gist.body.decode("utf-8"), "public_host": listed.get("public_host", ""),
            "tag_icons": {t: icons[t] for t in video.get("tags", []) if t in icons}}


def _public_video(vid: str) -> dict | None:
    found = wl_video(vid)
    if not isinstance(found, dict):
        return None
    ratings = list(_WL_RATINGS_FENCE_RE.finditer(found["gist"]))
    long = wl_long(vid)
    return {**found, "gist": found["gist"][:ratings[-1].start()] if ratings else found["gist"],
            "long": long.body.decode("utf-8") if long.status_code == 200 else ""}


@app.post("/api/wl/leaving")
def wl_leaving(body: _WlLeavingBody):
    if body.state not in ("confirmed", "kept", None):  # "removed" is for what took it off, once it is true
        return JSONResponse({"ok": False, "error": "bad_state", "message": "state must be confirmed, kept or null"},
                            status_code=400)
    now = {v["id"]: v["leaving"] for v in _wl_payload()["videos"]}
    # Only from staging can a video be let go: a stale "Remove" must not override a "keep". (null is Undo.)
    ids = [v for v in body.ids if now.get(v) in (("staged",) if body.state == "confirmed" else ("staged", "confirmed", "kept"))]
    leaving.decide(_WL_ROOT, ids, body.state)
    return {"ok": True, "ids": ids}


@app.post("/api/wl/clear")
def wl_clear(body: _WlClearBody):
    if body.answer not in leaving.ANSWERS | {None}:
        return JSONResponse({"ok": False, "error": "bad_answer", "message": "answer must be all, best, none or null"},
                            status_code=400)
    ids = {v["id"] for v in _wl_payload()["videos"] if v["tags"][:1] == [body.topic] and v["id"] in set(body.ids)}
    changed = []
    with _wl_ratings_lock:
        ratings = _wl_load_ratings()
        for vid in ids:
            entry = dict(ratings.get(vid) or {})
            if body.answer is None and entry.pop("dropped", None) is None:
                continue
            if body.answer is not None:
                if entry.get("watched") or entry.get("dropped"):
                    continue
                entry["dropped"] = True
            entry["rated_at"] = datetime.now().isoformat(timespec="seconds")
            if set(entry) == {"rated_at"}:
                ratings.pop(vid, None)
            else:
                ratings[vid] = entry
            changed.append(vid)
        _wl_write_ratings(ratings)
    if body.answer is None:
        leaving.unmarked(_WL_ROOT, changed)
    leaving.answer(_WL_ROOT, body.topic, body.answer)
    return {"ok": True, "ids": changed}


def _wl_lean() -> dict[str, float]:
    return shown.lean(_WL_ROOT, {v["id"]: [f"channel {v['channel']}"] + [f"tag {t}" for t in v["tags"]]
                                 for v in _wl_payload()["videos"]})


@app.get("/api/wl/shown")
def wl_shown():
    return {"ok": True, **shown.state(_WL_ROOT), "lean": _wl_lean()}


@app.post("/api/wl/shown")
def wl_note_shown(body: _WlShownBody):
    known = {v["id"] for v in _wl_payload()["videos"]}
    return {"ok": True, **shown.note(_WL_ROOT, [v for v in body.passed if v in known],
                                     body.opened if body.opened in known else None, body.shuffle), "lean": _wl_lean()}


@app.get("/api/wl/search")
def wl_search(q: str = ""):
    return {"ok": True, "found": search.search(_WL_ROOT, q[:200])}


@app.get("/api/wl/page")
def wl_page_of(name: str):
    """One topic page (scripts/topic_page.py)."""
    pages = {p.stem: p for p in (_WL_ROOT / "pages").glob("*.json")}
    if name not in pages:
        return JSONResponse({"ok": False, "error": "not_found", "message": "no such page"}, status_code=404)
    return {"ok": True, "page": json.loads(pages[name].read_text(encoding="utf-8"))}


@app.get("/api/wl/excerpt")
def wl_excerpt(id: str):
    return _wl_text_file(id, _WL_ROOT / "excerpts", ".txt")


def run(host: str = "127.0.0.1", port: int = 7778) -> None:
    import uvicorn

    print(f"Rundown web app: http://{host}:{port}")
    if data.using_examples(_WL_ROOT):
        print(f"  data: sample corpus in {_WL_ROOT} (read-only; `python -m rundown init` makes your own)")
    else:
        print(f"  data: {_WL_ROOT}")
    if config.public_host():
        print(f"  public: read-only video pages on https://{config.public_host()}")
    print(f"  auth: {'ON (RUNDOWN_API_KEY set)' if config.api_key() else 'this machine and your tailnet only (no RUNDOWN_API_KEY)'}")
    uvicorn.run(app, host=host, port=port, log_level="warning")
