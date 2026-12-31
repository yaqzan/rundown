"""A throwaway copy of the app to test against: its own folder, port and server, gone afterwards.

It copies the project's files as they are in the working tree, new ones too (nothing gitignored). The list is
the sample (read-only, as on a fresh clone), or with --real N a wl/ of your own list with the N newest summaries,
which takes writes. The copy's server can't reach YouTube or Claude (no outside hosts, no programs started) and
has no rate limit. A run that is killed leaves its folder, %TEMP%\\rundown-scratch-*: delete that by hand.

    .\\.venv\\Scripts\\python.exe scripts\\scratch_app.py [--real N]     until Enter or Ctrl-C (in the background: scratch())

    from scratch_app import scratch                     # a script elsewhere puts scripts/ on sys.path first
    with scratch(real=20) as app, app.page("laptop") as page:    # desktop, laptop or phone: headless Edge
        page.goto("/wl")
        page.wait_for_selector(".row")                  # the search box does nothing before this
        print(app.url, app.root, page.writes)           # writes: (method, address, body) of what it sent

A page error closes the page and is raised as PageError. The page can't reach youtube.com or ytimg.com.
One Playwright per script: with app.page() in use, neither a second copy's page() nor your own will start.
"""
import argparse
import csv
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SCREENS = {"desktop": (2217, 1314, 1.5), "laptop": (1193, 738, 2.5), "phone": (402, 812, 3)}   # docs/displays.md
YOUTUBE = re.compile(r"^https?://([^/]+\.)?(youtube\.com|youtube-nocookie\.com|youtu\.be|ytimg\.com)/")
PER_VIDEO = ("summaries", "transcripts", "details", "excerpts", "long", "opinions")   # <rank>-<id>.x or <id>.x


class PageError(Exception):
    """The page under test threw."""


def copy_app(root: Path, real: int | None) -> None:
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, check=True,
                           creationflags=NO_WINDOW).stdout.decode("utf-8").split("\0")
    for name in filter(None, names):
        if (ROOT / name).is_file():   # not one deleted and not yet committed
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, root / name)
    if real is None:
        return
    live, wl = ROOT / "wl", root / "wl"
    wl.mkdir()
    for path in live.iterdir():   # the index files, ratings, tags..: not search.db, logs or backups
        if path.suffix in (".csv", ".json", ".jsonl", ".md") and not re.search("backup|before", path.name):
            shutil.copy2(path, wl / path.name)
    if (live / "pages").is_dir():
        shutil.copytree(live / "pages", wl / "pages")
    index = live / "index_enriched.csv"
    with (index if index.exists() else live / "index.csv").open(newline="", encoding="utf-8-sig") as f:
        ranked = [r["video_id"] for r in sorted(csv.DictReader(f), key=lambda r: int(r["wl_rank"] or 0))]
    summed = {p.stem[-11:] for p in (live / "summaries").glob("*.md")}
    newest = set([v for v in ranked if v in summed][:real])
    for folder in PER_VIDEO:
        (wl / folder).mkdir()
        for path in (live / folder).glob("*"):
            if path.is_file() and path.stem[-11:] in newest:
                shutil.copy2(path, wl / folder / path.name)


def serve(root: str, token: str) -> None:
    """The child process: the copy's server, cut off from outside. Ends when its parent does."""
    resolve = socket.getaddrinfo

    def local_only(host, *args, **kwargs):
        if host not in (None, "127.0.0.1", "localhost", "::1"):
            raise socket.gaierror(f"scratch copy: {host} is out of reach")
        return resolve(host, *args, **kwargs)

    def no_programs(*args, **kwargs):   # claude -p, the writers, speak.py, a transcript browser
        raise OSError("scratch copy: starts no programs")

    socket.getaddrinfo, subprocess.Popen.__init__ = local_only, no_programs
    sys.path.insert(0, root)
    from rundown import extractors, saved

    def no_transcript(*args, **kwargs):
        raise extractors.ExtractionError(["scratch copy: YouTube is never asked"])

    extractors.extract = no_transcript   # before server.py takes the name
    saved.start = lambda root: None      # the thread that retries owed transcripts
    from rundown import server
    import uvicorn
    assert Path(server.__file__).is_relative_to(Path(root).resolve()), server.__file__
    server._GLOBAL_LIMIT = server._EXTRACT_LIMIT = 10**9

    @server.app.middleware("http")
    async def signed(request, call_next):
        response = await call_next(request)
        response.headers["X-Scratch"] = token
        return response

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    Path(root, "port").write_text(str(sock.getsockname()[1]))
    threading.Thread(target=lambda: (sys.stdin.buffer.read(), os._exit(0)), daemon=True).start()
    uvicorn.Server(uvicorn.Config(server.app, log_level="warning")).run(sockets=[sock])


class App:
    def __init__(self, root: Path):
        self.root, self.port, self.url = root, 0, ""
        self._playwright = self._browser = None

    def wait(self, proc: subprocess.Popen, token: str) -> None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        until = time.monotonic() + 90
        while proc.poll() is None and time.monotonic() < until:
            try:
                self.port = int((self.root / "port").read_text())
                self.url = f"http://127.0.0.1:{self.port}"
                with opener.open(self.url + "/api/health", timeout=10) as answer:
                    if answer.headers.get("X-Scratch") != token:
                        raise RuntimeError(f"{self.url} is answered by a server this didn't start")
                    return
            except (OSError, ValueError):
                time.sleep(0.2)
        log = (self.root / "server.log").read_text(encoding="utf-8", errors="replace")
        raise RuntimeError(f"the copy's server didn't come up:\n{log[-3000:]}")

    @contextmanager
    def page(self, screen: str = "desktop"):
        width, height, dpr = SCREENS[screen]
        if not self._browser:
            from playwright.sync_api import sync_playwright
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(channel="msedge", headless=True)
        context = self._browser.new_context(
            base_url=self.url, viewport={"width": width, "height": height}, device_scale_factor=dpr,
            is_mobile=screen == "phone", has_touch=screen == "phone", service_workers="block")
        context.route(YOUTUBE, lambda route: route.abort())
        page, errors = context.new_page(), []
        page.writes = []
        page.on("request", lambda r: r.method in ("GET", "HEAD", "OPTIONS")
                or page.writes.append((r.method, r.url, r.post_data)))
        page.on("pageerror", lambda e: (errors.append(e), page.close()))   # closing ends whatever is waiting
        try:
            yield page
            context.cookies()   # lets an error still on its way arrive
        except Exception as e:
            if errors:
                raise PageError(str(errors[0])) from e
            raise
        else:
            if errors:
                raise PageError(str(errors[0]))
        finally:
            context.close()

    def close(self) -> None:
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()


@contextmanager
def scratch(real: int | None = None):
    app, proc = App(Path(tempfile.mkdtemp(prefix="rundown-scratch-"))), None
    try:
        copy_app(app.root, real)
        token = secrets.token_hex(8)
        env = {k: v for k, v in os.environ.items() if not k.startswith("RUNDOWN_")}
        with (app.root / "server.log").open("wb") as log:
            proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--serve", str(app.root), token], cwd=app.root,
                env={**env, "PYTHONUTF8": "1", "TMP": str(app.root), "TEMP": str(app.root)},   # the sample's search.db
                stdin=subprocess.PIPE, stdout=log, stderr=log, creationflags=NO_WINDOW)
        app.wait(proc, token)
        yield app
    finally:
        try:
            app.close()
        finally:
            if proc:
                proc.kill()
                proc.wait()
                proc.stdin.close()
            for _ in range(50):   # Windows lets go of a dead process's files a moment later
                shutil.rmtree(app.root, ignore_errors=True)
                if not app.root.exists():
                    break
                time.sleep(0.1)


def extension_copy(port: int, out: Path) -> Path:
    """extension/ pointed at a copy's server, and nowhere else when that one stops."""
    shutil.copytree(ROOT / "extension", out)
    for name, old, new in (("manifest.json", "127.0.0.1:7778", f"127.0.0.1:{port}"),
                           ("background.js", "127.0.0.1:7778", f"127.0.0.1:{port}"),
                           ("background.js", "'http://rundown'", "'http://127.0.0.1:9'")):
        text = (out / name).read_text(encoding="utf-8")
        assert old in text, f"{name} no longer says {old}"
        (out / name).write_text(text.replace(old, new), encoding="utf-8")
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--real", type=int, metavar="N", help="your own list with the N newest summaries, not the sample")
    a = p.parse_args()
    with scratch(a.real) as app:
        print(f"{app.url}/wl\n{app.root}\nEnter or Ctrl-C to stop", flush=True)
        try:
            input()
        except (KeyboardInterrupt, EOFError):
            pass


if __name__ == "__main__":
    serve(*sys.argv[2:]) if sys.argv[1:2] == ["--serve"] else main()
