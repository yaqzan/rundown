# Watch-Later pipeline (wl/)

Backlog system over a watch-later corpus. Everything is file-state; every
stage is resumable and rerunnable.

## Data location (plug-and-play contract)

- `wl/` at the repo root is the owner's corpus and is gitignored wholesale
  (incl. taste.md + channels.md). `rundown/data.py` decides the board's root
  once at server start: `wl/` if it exists, else the read-only fictional
  sample in `examples/wl/` (8 videos, ids `sample000NN`).
- On the sample, every POST under `/api/wl/` returns 409 `sample_data`
  (middleware guard in server.py); `/api/health` reports `sample_data`.
- `rundown init` creates `wl/` with template taste/channels + empty stores;
  `init --sample` copies the whole sample. Never overwrites an existing `wl/`.
- Pipeline scripts use CWD-relative `wl/`: run them from the repo root.
- Never put real titles/channels/ids into `examples/` or tracked docs.

## Data files (wl/)

| File | Owner | Contents |
|---|---|---|
| index_enriched.csv | wlrun + infer_added | per-video extraction row: rank (1=newest add), status, title/channel/upload_date, words, wpm inputs, inferred_added, sought_out |
| transcripts/ excerpts/ | wlrun | full text + ~850-word samples |
| details/<id>.json | wlrun + edge_grab | timed lines, description, chapters, most-replayed curve, tags, counts (`rundown/details.py`). Fetched since 2026-12-22 only. `gist_input.py` reads the timed lines and chapters |
| tiers.csv | tiering batches + inherit | PRE-gist verdicts: grade S–D, mode watch/either/gist, score, reason, confidence (append-only, last row per id wins) |
| ratings.json | board | user ratings: rating, mode, stage (when the rating was given: pre = guess, post = verdict), watched, dropped ("Not for me"), user_score, pre_rating/pre_user_score (the guess a verdict replaced) |
| evals.json | board | post-gist review: watch_need, consumed_via watched/gisted/both, note (older entries: enjoyment/interest/utility 1–5) |
| watch-whole.json | sweeps and the owner's rulings | `{id: why}`: watched whole or not at all (comedy, basketball footage). For summaries from before the verdict set `watch_whole`; the server reads both and then shows no parts |
| summaries/NNNN-<id>.md | gist agents | the gists; end with a RATINGS json fence (see gist.md contract) |
| gist-queue.json | curate_queue + board + skill | pending/done/skipped gist work |
| saved.json | rundown/saved.py | videos added one at a time (share button, pasted link, or the sync; `listed` = when read off YouTube's list), and which still owe a transcript |
| sync.json | rundown/wlsync.py | when the extension's next read of Watch Later is due, the last good one, why the last one failed |
| youtube.json | rundown/ytwatched.py | read videos reported to YouTube as watched, and the older ones held back (extension.md) |
| auto.json | rundown/automark.py | videos marked by themselves or unticked (neither again), where the last watch-history read began, the catch-up's list (extension.md "Watched and read") |
| left.json | mark_left | videos no longer on the list: `removed` (owner took it off = watched) or `gone` (private/deleted) |
| shown.json, events.jsonl | rundown/shown.py | what the feed passed over (today's draw), and every showing, opening, finish and grade (what "For you" leans on) |
| leaving.json | board + scripts/leaving.py | videos the owner confirmed for removal from YouTube's list, kept there, or that are removed |
| tag-list.json | the owner's approved list (2026-12-24), by hand | shelf -> tag -> what it covers: the only tags there are, and the order of the Topics tab |
| shelf.json | gist_write / by hand | video id -> `fast`, `slow` or `lasting`: how soon it goes out of date. An entry is never written over |
| opinions/<id>.json | gist_write --opinion | Claude's take on one summary (below) |
| opinion-manner.md | by hand | takes you liked, as examples of the manner; private, like manner.md |
| audio/<id>.<voice>[.long].mp3 | scripts/speak.py | a summary read aloud (below) |
| voice.json | by hand | `{"voice": "bm_george"}`, the voice Listen uses; `runners_up` beside it is only a record |
| tag-icons.json | by hand | tag -> `{icon, svg}`: what goes inside a 24x24 svg (Lucide, ISC), one per tag, for the watch page. A tag added to the list wants one here |
| tags.json | gist_write / by hand | video id -> its tags, main one first; `[]` = none fits. An entry is never written over |
| long/NNNN-<id>.md | gist_write --long | the long version beside a short summary: only text, a `## ` line over each chapter |
| chapters.json | gist_write | video id -> `[[second, title]]`, the video's own chapters, asked of YouTube once; `[]` = none |
| lists.json | gist_write / by hand | video id -> its items, for a video whose summary is numbered; `[]` = prose. An entry is never written over |
| cleared.json | board | the owner's answer for a tag of old videos |
| pages/<name>.json | topic_page | topic pages; `pages/reading/` keeps what each transcript gave |
| ranks.json | board | your ranking of finished videos (below) |

Also in wl/: `manner.md` (how summaries should sound), `taste.md` (the rubric — grade=appeal, mode, datedness,
visual-necessity, already-known discount, fickle-human rule),
`channels.md` (per-channel priors incl. `assess=prior-only` = skip gist).

**Backups under `wl/`** (gitignored, from the 2026-12-23 rewrite): `summaries-old/` (July), `summaries-before-funnel3/`, `summaries-before-voice1/`,
`summaries-backup-20261223*/`, `ratings-before-*.json`, `evals-before-*.json`. Safe to delete once the owner is happy with what replaced them.

## Scripts (run order for a fresh corpus)

wlrun (sweep) → backfill_meta → infer_added → gen_worksheet →
inherit_priors (free channel-prior fill) → meta_prep + Haiku agents →
merge_meta → batch_prep/calib_prep + Sonnet agents (excerpt tiering) →
gist_write --new (summaries; `/gist-run` skill) → pilot_select as needed.

## Regrabbing the list

New adds come in by themselves through the extension (extension.md "Watch Later sync"). A regrab is for the first
import and for `mark_left.py`, which needs the whole list.

New saves go on top, so wl_rank (1 = newest) shifts. Before `wlrun` on a fresh
wl.txt, add the number of new videos to every existing wl_rank in index.csv, or
new and old rows share ranks. The phone can save a video at any moment and only the server's own lock guards the
index files: stop the `rundown` service while wlrun, backfill_meta, infer_added or an import runs, or a save (or half
the page) is lost without a word. Same reason: no second server on the live `wl/`. Then `python scripts/mark_left.py [--apply]`.

Owner rule (2026-12-22): a video that left the list was watched, unless YouTube
took it down, which is `gone` and not watched, or it was marked "Not for me"
(`dropped` in ratings.json), which is never watched. Both vanish from the list the same
way, so mark_left asks YouTube about each one. A half-loaded list would mark the
backlog watched, so it refuses when the oldest known video is missing (a short
load always loses that end; `--tail-ok` if it really is gone) or over 100 left at
once. An existing `watched` value is never changed, and a video that is re-added
loses only a mark this script made (`set_watched` in left.json).

## Saving one video from the phone

`GET /api/wl/save?url=` (`rundown/saved.py`) is what the iPhone Shortcut calls; it answers in words for the
notification. The video gets rank 1 in both index files (all others move down) with status `pending`, then one
background thread fetches the transcript (`ytdlp,api`, never the browser).
- A block means nobody asks YouTube for 6 h (`quiet_until`), and costs the video no try; other failures retry after 10 min, 1 h, 6 h, 24 h, since
  captions often come hours after an upload. A restart picks up what is owed.
- The summary follows as soon as the transcript is in (`saved.then`, set by the server; next section).
- These videos are only in Rundown, so `mark_left.py` skips everything in saved.json without `listed`. Don't drop
  that: a regrab would mark each of them watched.
- The page is left alone (owner, 2026-12-22: "It can remain at the bottom and our Claude runs can basically gist
  it"): a new one sits low in Best first until its summary gives it a grade.

## Pasted links, end to end

Owner (2026-12-23): handing over a transcript to paste into Claude "is the old funnel"; a link runs all the way through.
- `POST /api/wl/run` (from either page, `static/jobs.js`) **answers at once** (owner, 2026-12-24); never fetch in the
  request again. Behind it `rundown/summarize.py` gets the transcript unless wl/ has it (`ask`: the whole strategy chain,
  one video at a time), `saved.keep` puts the video on the list, and one background thread runs `gist_write.py --apply <id>`
  (its output goes to `wl/gist-write.log`). `GET /api/wl/run?id=a&id=b` says how each is doing: `fetching`, `writing`,
  `done`, `failed` with why, or `none`. One call for all of them, or a few pastes would use up the rate limit.
- `/?url=` runs by itself, except when another website sent the visit (owner, 2026-12-23): `GET /` redirects that to
  `&ask=1` (by `Sec-Fetch-Site`) and the page waits for a click. The page only self-runs at the path `/`, so
  `/static/index.html` can't skip the check.
- **No captions yet: it is tried again by itself**, as a shared one is (`saved.later`; owner, 2027-01-01), and its summary follows. The answer is `failed` with
  `again: true`, so an extension that doesn't know `again` still says something true. The row on the page stays and looks once a minute.
- A video new to the list goes into saved.json too (same `mark_left.py` reason as above); one from a grab does not,
  unless it waits for captions (then with `listed`, so a regrab still counts it).
- What a restart drops, the page asks for again when it is next open; a saved video is also picked up by the 5:30 task.
  Claude being down shows on the row, with "Try again".

## Summaries (`scripts/gist_write.py`)

The funnel (2026-12-23). `--saved` (the catch-up, daily 5:30 "Rundown Gists" task, `ops/windows/install-gist-task.ps1`), `--new N`,
`--redo N` or ids; dry run without `--apply`. **Every writing run also tags** (`tag_videos`, owner 2026-12-24):
videos with no entry in `tags.json` get every tag of `tag-list.json` that fits, by title, channel and subtitle, sonnet, 150
a call, the newest 300 at most, so a paste or share is tagged with its summary and everything else at 5:30. It runs after
the summaries and never writes over an entry (`tests/test_tags.py`), so tags changed by hand stay; delete a video's line
(if it is the last one, the comma above it too: a file that doesn't parse shows no tags and stops tagging) to have it
tagged again. `--tags --apply` tags everything untagged (the library took 71 s). A new tag in the list reaches
only videos tagged after it. **To give the library a tag added later** (done once, 2026-12-25): back up `tags.json`,
judge each video on its summary and what is known of the channel, not on keywords (a short line each first, the full
summary for the likely ones, then channel and title again for the rest), and only append to entries, so the first tag
stays put. Give it an icon in `tag-icons.json`. **All tags were checked against the full summaries once** (owner, 2027-01-01; `wl/prose/tags/`): 336 of 2,388 videos
changed, the comedy tag and two entries set by hand left alone. Undo: `wl/tags.backup-2027-01-01-recheck.json`. `topics.json`, `topics-none.json` and `areas.json` are the one-topic scheme this replaced:
nothing reads them.

Per video, all through `claude -p` with no settings, no MCP and an empty folder:

| Step | Model | Prompt (`rundown/prompts/`) |
|---|---|---|
| Is it a list, and does the title say so? | Sonnet | `IS_LIST` in the script; the answer is kept in `lists.json` |
| Write the summary | Sonnet 5.6 | `summary.md` + `manner.md` (`wl/manner.md` where there is one), `{words}` from the transcript's length |
| ... of a list video, numbered | Sonnet 5.6 | `numbered.md` |
| ... of a long video (10,000 words spoken up), in chapters | Sonnet 5.6 | the same brief with `long.md` in it |
| Check it against the transcript, fix misheard names | Sonnet | `STRICT` in the script for prose, `CHECK` for lists and subtitles; code swaps the quotes |
| A long one: lines that don't sound right, then the facts again | Opus, high effort | `ear.md` without the transcript, then `LAST` (`STRICT` and lost jokes or references) |
| Worth watching, scores, does the title deliver | Opus | `verdict.md` + taste.md + channels.md + cover and three frames |
| Parts worth seeing (skipped when `unnecessary`; none is a fine answer) | Opus | `parts.md` + `watch_why`, cover and frames |
| One paragraph from beyond the video | Opus 4.6, web search | `take.md`, sources listed, may be empty. Where the model refuses (videos about viruses) the summary goes out without it |
| The line under the title (`expect`) | Opus | `subtitle.md`, ten videos per call so no two are alike |
| A headline over that paragraph | Opus, then Sonnet checks it (about 1 in 50 overreached) | `headline.md`, twenty per call; `--heads` writes any that are missing |

- **The briefs and models were chosen by the owner in 14 blind rounds** (log: `wl/prose/style.md`, texts in `wl/prose/r*`).
  Keep them short and don't add a rule per complaint: at over 6,000 words of rules the owner called the result "so poorly
  written". AI judges are no guide to their taste: they preferred that version 35 to 5.
- **Sonnet writes, in the manner of Opus 4.6** (owner's blind picks, 2026-12-27; `wl/prose/para/`). `wl/manner.md` holds pieces of two
  summaries the owner called perfect: one opening, two middle paragraphs, two endings. It tied with both given whole (2 to 2) at under half
  the prompt; an invented story in their place lost 0 to 4, so that is only what the repo ships. What the owner minds: a first paragraph
  that says what the story will teach, and an ending on a long sentence.
- **`STRICT` counts a small invented detail, feeling or closing moral as a mistake.** Of 24 known mistakes it caught 22, `CHECK` 2.
- **A long video gets a long summary** (owner, 2026-12-27; `wl/prose/para/longer*.py`). From `LONG_FROM` words **spoken** ("I don't think
  we should measure by the length of the video"), and a list video too (below). A new one gets only that; one that had a short summary keeps it and gets the
  long one beside it (`--long N` or ids, dry run without `--apply`; `tests/test_long.py`).
  - Length: **15% of what is said, from about 4,000 words spoken up** (`SHARE`; below that about 570 words, or less for short talk). One line
    with no step at `LONG_FROM`, which only decides on chapters. The owner turned down a steeper curve through the texts they liked:
    "overfitting for the garfield video". That one keeps its 30%, and the others written before the rule keep theirs.
  - **One brief, not two** (`brief()`): `{limit}` and `{long}` in `summary.md` are all that differs. What code can count or keep (length, list or
    not) code decides; what has to be read (interview, funny or not) the writer does. Don't fold `numbered.md` in: its answer has another shape.
  - `long.md` asks for scenes and jokes played out, not for more points: the owner found a longer text of facts had lost "the humor".
  - Over `STRETCH` words it is written in pieces, cut near a chapter: asked for 7,900 words at once, a model stopped at 5,500.
  - Chapters are the video's own where it has them ("based on the actual chapters"). YouTube is asked signed out; after a refusal, no more that run.
  - `ear.md` exists because a true sentence that leads nowhere passes every fact check ("feels extremely awkward there").
  - $0.60 a video, several dollars for the giants, about nine minutes for one of 77,000 words.
- **A list video gets a numbered summary** (`numbered: 1`; owner, 2026-12-26: "13 Things I Wish I Knew" "should be numbered", but "be
  selective"). Both have to hold: the video goes through separate items, and its title says so by a count or a set
  ("every", "best", "mistakes"). About 130 videos are lists without a title that says so; they stay prose. In the file:
  an opening paragraph, then a line `3. **Heading** text` per item, no blank lines between; a countdown keeps its numbers.
  Over 25 items (`LINES`) each is one short sentence. Sonnet writes these: a third of Opus 4.6's mistakes in ten videos,
  and picked blind 2 to 1; what decided was length ("The conciseness is great"), headings that read on their own and no
  em dashes. Don't ask for a closing line: every model made up a moral. (`wl/prose/numbered/`)
- **A list video over `LONG_FROM` words gets both** (owner, 2027-01-01): the numbered summary, and a long version beside it in `wl/long/`, made by
  the next daily run (`long_lists`), so a pasted link doesn't wait for it. One that fails three days running: `--long`.
- **Prompts are not stored for reuse** (`ask`, `store`), except for the paragraph from beyond the video. Measured on three videos: nothing but that web
  search and part of the verdict prompt was ever read back. Claude's take also searches, and is not measured. Everything else went from $0.60 to $0.43;
  the paragraph without storing went up from $0.38 to $0.58.
- `--numbered N` (or ids; dry run without `--apply`) turns the prose summaries of the videos in `lists.json` into numbered
  ones, from the old text and the transcript. Only the summary and the wording of the parts change; the old page is in
  `wl/summaries-before-numbered/`. An entry of `lists.json` is never written over: `[]` by hand keeps a video in prose.
- **The presenter tells it** (`voice: 1`; owner, 2026-12-24, after a side-by-side on five videos,
  `wl/prose/voice1/`): the summary is first person, except that an interview
  (asked and answered, or a host with a guest) is told in the third person (owner, 2026-12-25); the extra paragraph is about the point the video makes, not a
  name it passes. Summaries without `voice` are the older third-person ones.
- **Older ones are written afresh with `scripts/gist_retell.py`** (`--next N` or ids, dry run without `--apply`; owner, 2026-12-27: "I like the
  rewrite idea"). Moving "he" to "I" in the old text (`gist_voice.py`, 30 pages, 2026-12-25) cost more with a strict check and kept lines like "I
  identify three causes". On 20 videos a strict reader found 55 wrong claims in the old texts, none in the new. The page keeps its grades, scores and
  parts (only their wording is brought along); the line under the title is changed only where it calls the presenter "he", and "One more thing" only
  where it is about a side detail. A page is done once its old one is in `wl/summaries-before-retell/`; copy that back to undo it. Under 60 words
  a minute and under 1,500 in all (music, driving) nobody tells it: those are left alone. `--light` leaves out the last check, about a fifth
  cheaper (it made about one small fix a page).
- **`HUMOR`** goes into the short brief: two tellings of one video pick different jokes, all of them the presenter's own. `corrected()` finds
  every fix's place in the text as given, and drops one that would say a sentence twice (a moved sentence did).
- `funnel: 3` in the RATINGS json marks these. `--redo` replaces lower ones and keeps the old file in
  `wl/summaries-before-funnel3/` (July's are in `wl/summaries-old/`). Nothing else overwrites a summary. `long: 1`: its only summary is a long one.
- Older transcripts have no times: they are worked out from each word's place (213 videos with known times: 7 s off in
  the middle case, 14 s for 90% of lines, 42 s in the worst tenth), and parts start 5 s early.
- **Grades are relative**: `--grades` ranks all `reader_score`s and sets the letters (S 7%, A 25, B 40, C 20, D 8);
  new ones use the saved cut-offs. The owner's July ratings are not a target: mostly guesses, and they don't remember them.
- Worth watching is judged from pictures too (owner: "suggest when a video is worth watching over just reading"): the
  frames are `i.ytimg.com/vi/<id>/hq1-3.jpg`, not behind the bot check.
- Claude being down costs a video no try; three unusable answers and it waits for a person (`wl/gist-tries.json`).
- Editing a summary in place doesn't refresh its verdict on the board (the cache goes by the folder's time): add and
  remove any file in `wl/summaries/` afterwards.

## Transcripts through a signed-out browser (when wlrun is blocked)

**Never open videos in the owner's signed-in browser to read them** (owner, 2026-12-23): it fills their watch history
and shapes their recommendations. The 216 of 2026-12-22 were read that way, before the rule. `edge-grab.js` refuses a signed-in
page, `ytdlp.py` sends no cookies, and the signed-in Edge opens only the Watch Later list page.

- `python scripts/edge_grab.py run -n 25` opens a hidden Edge of its own with no account, reads the transcript panel (15-35 s
  between videos) and stores each result as `wl/edge/<id>.json`, with description, chapters and the most-replayed curve.
- Any `STOPPED`: leave it for hours. Never solve a captcha, never retry straight away.
- Then `edge_grab.py import`, check each `look:` line (cut short, odd language, unavailable), `--apply`, `backfill_meta.py`,
  `infer_added.py`. After "no clean transcript" the late text can land in the NEXT video (it happened): retry the failed
  ones first, a `same transcript as` refusal then names the wrong one. Delete its `wl/edge/<id>.json` and read it again.
- Phone saves: after a block the next try is the same kind of browser's (`saved.py`, `blocked`), then they take turns.
- A signed-out browser can't read age-restricted videos. Those stay without a summary, unless the owner names one to read in
  their own browser (done once, 2026-12-26). `edge_grab.py import` skips it, because the index already calls it finished: leave
  that id out of what `_load_resume` returns.

## Taking videos off YouTube's list

YouTube's API can't reach Watch Later, so it happens in the owner's signed-in browser. It opens no video, so nothing lands
in the history. Finishing and ranking a video approves it; "Not for me" needs Remove on Done
(`wl/leaving.json`; board-ui.md); finished with neither can't be removed. The extension removes them
when they next open their Watch Later (extension.md "Removals"). `python scripts/leaving.py` shows what waits.
Without the extension, and only with the owner's OK for that run:
1. Open youtube.com/playlist?list=WL in their Edge, paste `scripts/wl-remove.js`, `rundownRemove.run([ids], true)` for a dry
   run, then without `true`. Each click is checked against YouTube's own data: this row, this list, removal.
2. `python scripts/leaving.py done <rundownRemove.removed>`, never `.missing`: a half-loaded page looks the same. Copy the
   list on the same visit, after removing; `mark_left.py` settles the missing ones.
`mark_left.py` skips what we removed; one the owner puts back on YouTube's list needs its entry deleted from `leaving.json`.

## Topic pages (`scripts/topic_page.py`)

One page for a whole topic (`wl/pages/<name>.json`, the Topics tab): each game, book or tool, which of the owner's videos named it
and what each said, split by whether they own it. Board games was the first (2026-12-23); its command is in the script's help.
Which video said what comes from the reading, never from the joining step.

## Gist system (Phase 4)

- Prompt contract: `rundown/prompts/gist.md`. Output sections TITLE → WATCH
  VERDICT → GIST → TAKEAWAYS → CREDIBILITY → VISUALS AUDIT → CLAUDE'S TAKE →
  RATINGS json (watch_parts, claude_interest 1–5, claude_score 0–100, predicted_user
  E/I/U, post_grade, post_mode, watch_need + watch_why, watch_whole, expect, purpose,
  visual_reconstructible, confidence).
- **post supplants pre**: once a gist exists its verdicts replace tiers.csv
  values everywhere (the first guess is in the grade box tooltip).
- `/gist-run` skill: runs `gist_write.py` over many videos, then the grades.

## Claude's take (owner, 2026-12-30)

What Claude itself thinks of a summary, **only when a button is pressed**, on the board and in the extension; never
backfilled, never on the public side. `rundown/opinions.py` runs `gist_write.py --opinion <id> --apply` behind the
request; the answer is kept, so asking again costs nothing. Delete the file to have it written again.
- `prompts/opinion.md` + `wl/opinion-manner.md`, **Sonnet 5.6 at medium effort with web search**, about 30 s and
  $0.10-0.25 at API prices. Picked blind in four rounds (`wl/prose/claude-take/`): Sonnet over Opus 4.6, Opus 5.6 and
  Fable 5.2 for flow and a digestible length; with example takes over without ("elegantly, simply"). They asked for
  "elegance rather than simplicity", so don't ask it for short or plain sentences.

## Shelf life (owner, 2026-12-30: "do it for all the videos")

`shelf.json`, asked once per video by title, channel and subtitle (`shelve`, `prompts/shelf.md`, Sonnet, 150 a
call). Every writing run does new ones after tagging; `--shelf --apply` does all that are missing (the first 2,446 took
17 calls, 230k tokens, under 1% of the weekly limit). "For you" sinks stale ones (board-ui.md); nothing else reads it.

## Listen (owner, 2026-12-30: "implement it well ... whatever voice we can get")

A summary read aloud. `rundown/listen.py` runs `scripts/speak.py` in `.venv-tts` (Kokoro-82M, free,
on this computer; setup in INSTALL.md) when the button is pressed; the MP3 is kept and made again if the summary is
rewritten. CPU only, about 11 times faster than speech: 5 minutes of audio in 30 s, about 2 MB. `spoken()` decides
what is said: title and channel, the summary, "One more thing"; never the ratings, sources or parts to watch.
- Smart App Control (on this PC) blocked spaCy 3.8.21's new DLL: `spacy==3.8.7` is pinned. Don't turn the
  protection off for it.
- The voice was picked blind in a tournament (`wl/voices/`, `make.py`). No estate-licensed Alan Watts voice was found
  (one search, 2026-12-30), and a real person is not to be cloned without one.
- **Voices** (`wl/voice.json`): the owner's four from the tournament, favourite first. The player switches between them
  (owner: "a simple, quick switch up if I need a little bit of a fresh perspective"). Audio is in `wl/audio/`, or
  `RUNDOWN_AUDIO_DIR` in `.env` (here the B: drive).
- **Backfill**: the "Rundown Audio" task (`ops/windows/install-audio-task.ps1`, at logon and daily) runs
  `speak.py --all --apply`: every summary and long version, the favourite voice for all of them before the next voice
  (owner: "that way we always have one voice available earlier"). One voice is about 15 h and 5 GB, four about 60 h and
  19 GB; no tokens. Several at once is no faster (about 11 times real time either way). Log: `wl/speak.log`.

## Calibration principles (do not regress)

- PRE-gist grade = predicted APPEAL (knowingly clickbait-gameable). Substance authority = POST-gist.
- User's verdict/eval always wins display (a bare guess from before the gist steps
  aside for Claude's grade, board-ui.md "Row"); Claude's stays as its own track —
  never blend the two, the mapping between them IS the product.
- **The July ratings are gone** (owner, 2026-12-23: "I have no idea where \"my\" ratings came from but lets clear that out"). They
  were quick guesses from titles, made in one sitting on 2026-07-27 to calibrate the first version: 231 grades, 111 read/watch picks and the
  scores of four videos never finished. Kept only in `wl/ratings-before-audit-20261223.json` and `wl/evals-before-july-cleared-20261223.json`.
  Don't calibrate against them. What `taste.md` had drawn from those letters came out on 2026-12-31, and `anchors.md`, which was only them
  (both as they were: `wl/backup-20261231-taste/`). `channels.md` rests on the owner's words and Liked list.
- User evals are suggestions from a self-described fickle human: single
  outliers don't move the model, repeated signals do.
- Everything on the list passed the user's interest bar once: grade asks
  "how interesting", never "whether". Not wanting it is `dropped` ("Not for me"),
  never a low grade; the gist queue passes over those. `taste-mismatch` is rare.

## Ranking (`rundown/ranks.py`)

Arbiter's model (its `ranking-scoring-design.md`), on your finished videos. Replaced hand scoring (owner, 2026-12-27).
**One question, "Which was most worth your time?"** (owner, 2027-01-01), in place of Enjoy, Learn and Use: three stalled at 3 rounds of 39.
The Enjoy answers count as its first ones; the file keeps all three old lists untouched.
- `wl/ranks.json`: under `worth`, a list of answers: a round (`tiers`,
  best first) or one placement (`placed`, the two neighbour `pairs`, `seed`). **What was said is stored; scores are
  refit from all of it on every read** (`rundown/recelo.py`, Bradley-Terry / Plackett-Luce; read its docstring).
- A round is never scored as duels. A placement keeps only the neighbours (the rest came from the scores) and starts
  midway between them (`seed`), or the flat prior would pull it off the spot. The fit moves the neighbours too, so a
  placed video is under the one and over the other, not always right beside them.
- `ROUNDS = 2`: each video is in two rounds before it counts as ranked (Arbiter asks 4). Simulated on 18
  videos: 6 rounds in all, about 1.2 places off; 4 rounds each, 12 in all, 0.5 off.
- The grade is a video's place among ranked videos, on the same shares as Claude's.
  `ranks.graded()` lays it over ratings.json for the board and Watch Later (`leaving`: ranked = reviewed, so queued to
  come off the list). ratings.json is never written with it; hand grades stand until a video is ranked. Scripts that
  read ratings.json directly see only what was said by hand.
- Not logged for "For you": a grade moves as other videos are ranked.
- Tests: `tests/test_ranks.py`, `tests/test_recelo.py`.
