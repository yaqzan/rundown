# The YouTube extension (`extension/`): the button, the Watch Later sync, watch history and removals

Owner, 2026-12-25: "on a YouTube video I can click a button and this just generates the whole pipeline
and maybe display it underneath right above the comments." An unpacked Manifest V3 extension, no build step.

- **Same pipeline as a pasted link**: `POST /api/wl/run`, then `GET /api/wl/run` every 5 s, then
  `GET /api/wl/video` (one video as the board has it, plus its summary file, its tags' icons and the public name).
  Nothing is started before the click.
- **The button says what a press does** (owner, 2026-12-30: "I don't know if it's going to generate it or just
  toggle it"): solid with a lines icon = the summary is there; dashed with a plus = a press writes one; while one is
  written it says so; plain = no word from the server. `peek()` only asks `GET /api/wl/run`, on each video and on
  coming back to the tab.
  A second press shuts the panel ("Hide summary"; owner, 2026-12-30: "Yes, close it"). After a wait it says "Read
  summary" and the first press goes to it instead.
- **Only `background.js` talks to the server.** Its requests carry `Sec-Fetch-Site: none` because of
  `host_permissions`, so `_own_device` lets them in as it is. A fetch from `content.js` counts as YouTube's and gets
  a 403: don't loosen the lock for it. (YouTube's own scripts could still press its buttons and read the panel; accepted.)
- **Where the server is**: 127.0.0.1:7778, else `http://rundown`, which must land on an https `.ts.net` address. No settings.
- **`content.js` builds elements, never HTML strings**: summaries are model output about strangers' videos, on a signed-in page.
- `place()` runs twice a second because YouTube changes video without a page load and redraws its rows. Its anchors
  are `#top-row #owner` (button) and `#below ytd-comments#comments` (panel): look there first when YouTube changes its page.
- The board's rules on parts hold here too (board-ui.md "Parts worth watching"): only parts the server passed are
  buttons, and none show for `unnecessary` or `watch_whole`.
- **The panel is the board's reader, copied** (owner, 2026-12-30: "not as elegant visually as the site ... just copy
  it over"): CSS, lede, channel line and tag icons, verdict with its tooltips and copy links, Short / Long with
  chapters (Long open), Listen, stills, parts as rows, Claude's take, meters, review and places. A change to the reader or the
  summary format in wl.html goes into `content.js` too. Dark is the board's YouTube-grey tint; a light set for a
  light YouTube. Left out: the title and the parts bar (YouTube has both), the grade buttons and note, "Not for me",
  the "Marked as read" Undo, lock-screen controls. "Rank again" opens the video on the board.
- **Fonts and audio come through `background.js` as base64**: YouTube's page can't load them from our address. Fonts
  become `FontFace`s from bytes, named `Rundown Roboto` / `Rundown Serif` (a plain "Roboto" would replace YouTube's);
  the MP3 plays from a blob. A tag icon is server text: only plain shapes and their geometry are built from it.
- **Listen** works as on the board (board-ui.md), on the same routes: it pauses `#movie_player video`, playing that
  pauses it; Hide or another video stops it. Speed, voice and place are kept in youtube.com's `localStorage`.
- **Claude's take** (watch-later.md) is a button under the summary, as on the board: `GET /api/wl/opinion` shows one
  already written, `POST` writes it, only at the press.
- **Your review** (owner, 2026-12-25: "more concise, no text input or anything"; since 2026-12-30 in the board's
  words and look): was the gist enough (`watch_need`), how you finished it (`consumed_via`), Finish, then "Rank it"
  (the board at `/wl#rank=<id>`) or your places. No grade or score buttons (owner, 2026-12-27) and no note: don't add
  them. It stores what the
  board's form stores and follows its rules (board-ui.md "Your review"): nothing sent per tap; all of it at Finish, or on Hide,
  another video or leaving the tab; only touched fields; only Finish marks it done.
  A failed save says so in the form, or on the button once the form is gone, and goes up again at the next press or
  leaving. No timer: an old draft sent by itself wrote over a newer review from the board. How starts as "Read it": YouTube plays by itself, so playing says nothing here.
- A time button waits for an ad to end: the ad plays in the same `<video>`.

## Watch Later sync (`sync.js`, `rundown/wlsync.py`)

Owner (2026-12-25): a way to stay connected that isn't an exported cookie ("is fragile cookie really the best
approach"), then "Build the sync".
- A content script reads `/playlist?list=WL` same-origin, so the browser's own login does it: no cookie file, no new
  permission. It opens no video. It only runs while a YouTube tab is open; adds made on the phone come in then.
- Server-paced: `POST /api/wl/sync/due` says yes to one tab per 30 min. YouTube refusing (429/403) or a list that
  isn't this library's keeps it away 6 h, doubling to 48 h.
- It sends everything read so far; the server asks for another page (100) until it sees **10 held videos in a row**,
  and takes only the unknown ones above that run (a list too short for one must be at least half held; then all
  its unknown ones). Known limit: 10+ old videos saved again at once, above newer ones, hide the newer ones. Don't go back to "stop at the first known one" (an old video saved
  again sits on top) or "add every unknown id" (a test walked a 2,400-video list and queued all of it).
- Added oldest first, so a restart half way leaves no gap. They are saved.json entries with `listed` (when first
  read), which Done treats like grabbed ones. So does mark_left, unless the list it is given was copied before
  then: without that, an old `wl.txt` marks every synced video watched. The sync never removes anything.
- Needs the first grab (INSTALL.md, step 4) and YouTube's list sorted by date added, newest first.
- Continuation pages are signed with `SAPISIDHASH` from `document.cookie`. Only tested signed out; it runs only when
  more than about 90 videos are new at once.
- A failure shows on the board beside the video count, from `wl/sync.json`; so does 3 days without a good read
  (extension off or not reloaded).

## Watched and read (`rundown/automark.py`; owner, 2026-12-30: "The automatic is a good start")

- **Watched**: after each accepted Watch Later read, `sync.js` reads `/feed/history` (newest first, so phone and TV
  count) and sends each video's progress; 80% or more marks it. It asks for more pages only until the server sees 10
  in a row from last time, 40 pages at most.
- **What was watched before** (the first history read, and one walk over all of Watch Later's progress bars) is only
  listed (`python scripts/auto_mark.py`, `--apply` to mark): bulk, and the owner hasn't seen it. A walk cut short
  starts over.
- **Read** (`content.js` `whenRead`, the same in wl.html): scrolled down until Finish, under the review, is on screen.
  **No timer** (owner, 2026-12-30: it marked videos they were a quarter through), and never without a scroll.
- **Heard**: Listen reaching its end. While it is playing, scrolling marks nothing (owner: "just wait until the
  listen finishes"); paused, the scroll counts.
- Where the verdict is "Watch it" or "Read it, then watch", scrolling doesn't mark (owner: "Yes, wait for watching")
  but Listen does (owner, 2026-12-30: "Finish them too").
- **Blanks only**: never where `watched` is set or "Not for me", and never twice: an unticked video stays unticked
  (`wl/auto.json`). "Not for me" pressed on a page that hadn't heard of the mark wins over it. No grade; the video
  waits under Rank like any finished one.

## Read counts as watched on YouTube (`rundown/ytwatched.py`, `sync.js` `tellWatched`)

Owner (2026-12-31): "mark a YouTube video as watched after I've read the summary within YouTube system, so it tracks
my algorithm", then "Build and test one".
- **No playback, no window**: it sends the two reports YouTube's player sends (the `playbackTracking` addresses on the
  watch page, `cmt`/`et` at the end), as `yt-dlp --mark-watched` does. Proven 2026-12-31: the video was at the top of
  the history at 100%. Undocumented, so it can stop working. Whether it moves recommendations as a played video does
  is unknown. **If history takes them but the feed ignores them**, the fallback discussed is real muted playback in a
  Chrome on a hidden Win32 desktop (Archivist `scraper/browser_window.py`), signed in by the owner.
- **Which**: finished, `consumed_via` "gisted", not "Not for me", 10 minutes after the later of the review and the
  tick (YouTube can't be told to forget).
  "watched"/"both" were played, so they are there already. What was read before the first run is held back:
  `python scripts/youtube_watched.py` lists it, `--apply [ids]` asks for it.
- **When**: only after a Watch Later read that was taken (the proof that this browser is signed in to the library's
  account: a second account would get the reports otherwise), 5 at most, so about every half hour.
- A video is done only when the history shows it with a bar of 80% or more (one opened to read its summary is there
  already, barely played), seen right after or at a later history read; one YouTube no longer plays is closed off.
  Three tries without that and it is left; the board's sync line says so (history paused, or YouTube changed).

## Removals (`sync.js` `clear()`)

Owner (2026-12-25): asked whether the extension ever removed watched videos, then "Build and test it".
- Only on arriving at `/playlist?list=WL` (the address is checked each second: YouTube changes page without loading).
- `GET /api/wl/leaving/next` lists the `confirmed` ids, asked again after each removal. For each, YouTube's `browse/edit_playlist` with
  `ACTION_REMOVE_VIDEO_BY_VIDEO_ID`, so no row has to be on screen. `POST /api/wl/leaving/done` only after
  `STATUS_SUCCEEDED`. Anything else leaves that one waiting and goes on; two in a row stops the run. Only a refusal
  is sent to the sync's error line. Refusals and the wrong-account quiet hold removals for hours.
- The open page keeps showing removed rows until reloaded.
- Known limits: it does not check which YouTube account is signed in beyond the wrong-account quiet; a video finished
  and ranked before it was put on the list is removed on the next visit.

**Testing.** Run a copy of the app with `scripts/scratch_app.py` (`scratch(real=N)`), get the extension pointed at it with
`extension_copy(app.port, app.root / "ext")`, and load that in Playwright:
`launch_persistent_context(channel="msedge", headless=True)` with `--load-extension`. Edge has other service workers:
take the one whose address ends in `/background.js` and that has `ASKS`. The fake watch page needs `ytd-watch-metadata #top-row #owner`, `ytd-comments#comments` in `#below`, a
`#movie_player video`, and YouTube's `require-trusted-types-for 'script'` header (give `wait_for_function` a function,
not an expression).
The owner has to press reload on the extension's card after a change, then reload any open YouTube tab.
For removals, answer `youtube.com` from `context.route` (a fake list page and `edit_playlist`): nothing real is
touched. A fake list the library doesn't hold trips the wrong-account quiet, so set `next` in `sync.json` far ahead.
For the sync, also patch `LIST` in `sync.js` to a public playlist (a channel's uploads, `UU...`) and compare the ids
added with yt-dlp's listing of the same playlist (the scratch copy fetches no transcripts).
For marking, fake `/feed/history` too: the first history read only lists, so a second one (drop `next` in `sync.json`,
reload) is what marks. A route on all of `youtube.com` also starves the board's embedded player, which then throws
`writeEmbed is not defined`: that one is the test's doing.
