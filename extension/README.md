# The Rundown browser extension

For Edge and Chrome. It works with the Rundown server on your own computer, so
[install that first](../INSTALL.md).

![Rundown beside Subscribe: solid on a video with a summary, dashed on one without](../docs/extension-button.webp)

**A button on every video.** Rundown, beside Subscribe, shows what a press will do: solid with a lines icon, the
summary is already written and opens (press again to close it); dashed with a plus, there is none yet. Press that one and the video joins your
list, Claude writes its summary, and it appears above the comments about a minute later, laid out as on your board: the
read-or-watch verdict, stills, the parts worth watching, and the long version where there is one. The times in it play
that part of the video. **Listen** reads it aloud and pauses the video; playing the video pauses it (it needs the
[voice setup](../INSTALL.md#optional-summaries-read-aloud) on the server). **Claude's take**, under it, is pressed for what Claude itself makes of
the video. Then a short review form: whether the summary was enough, how you finished it, and Finish. Then "Rank it"
opens your board, where you say where it goes among the ones before. Each new summary uses your Claude subscription, the same as a pasted link.

**Your Watch Later, kept current.** While a YouTube page is open, it reads your Watch Later list about every half hour
and sends the new ones to Rundown, which summarizes them.

**What you read counts as watched on YouTube.** Finish a video by its summary alone and, while a YouTube page is open
here, YouTube is told you watched it, so your history and recommendations know. Nothing plays: it sends what YouTube's
own player sends, and the video shows in your history, at its end. It waits at least 10 minutes (untick it or press
"Not for me" in that time and nothing is sent) and goes a few videos about every half hour. What you read before is
only listed, for `python scripts/youtube_watched.py --apply`. YouTube doesn't document this, so it can stop working;
the board then says so.

**Marking what you've finished.** Watch a video to 80% anywhere you're signed in to YouTube (phone and TV too, with
watch history on) and it counts as finished the next time a YouTube page is open here. So does a summary you scroll to
the bottom of (your review) or listen to the end of, here or on your board (scrolling doesn't count where it says to watch the video; listening does). No timer. It only fills blanks: untick one and it stays unticked.
What you had watched before is only listed, for `python scripts/auto_mark.py --apply`.

**Removing what you're done with.** Open your Watch Later on YouTube and the extension takes off what you've finished and ranked,
one every couple of seconds. Reload the page to see them gone. A video marked "Not for me" waits under Done on the
board until you press Remove. A finished one you haven't ranked stays on the list. "Don't remove" there keeps a finished one on it.

## Install

1. Open `edge://extensions` (or `chrome://extensions`) and turn on **Developer mode**.
2. Click **Load unpacked** and pick this `extension` folder.
3. Reload any YouTube tab that was already open.

The button shows up on the next video you open. For the Watch Later part, your list has to be
[imported once](../INSTALL.md#4-optional-import-a-watch-later-list), and sorted on YouTube by date added, newest first.

After you pull a new version of Rundown, press reload on the extension's card, then reload your YouTube tabs.

## What it can see

- It runs on `www.youtube.com` and nowhere else.
- On each video page it asks your Rundown whether that video has a summary.
- It talks to YouTube and to your own Rundown, at `http://127.0.0.1:7778` or on your Tailscale network. There is no other
  server and no tracking.
- It reads your YouTube watch history for how far you played each video, and sends the video ids and percentages to your
  own Rundown, which keeps the ids of the latest ones to know where to stop next time.
- It adds the videos you finished by reading to your YouTube watch history.
- It reads your Watch Later with the sign-in your browser already has. No password or cookie is stored or sent to
  Rundown.

## When something's wrong

| you see | try |
|---|---|
| No button | Reload the tab. Still none: check that the extension is on, then press reload on its card |
| "Can't reach Rundown. Is it running?" | Start the server. Does http://127.0.0.1:7778/wl open? |
| It says the board is showing the sample list | Run `.\rundown.cmd init` and restart the server |
| New Watch Later videos don't arrive | The board says why, beside the number of videos |
| The server is on another computer | It looks for `http://rundown` on your Tailscale network ([how](../INSTALL.md#6-optional-other-devices-with-tailscale)). For another name, change `TAILNET` in `background.js` |

It doesn't work with `RUNDOWN_API_KEY` set or on a port other than 7778.

There is no build step. How it works inside, and how to test a change:
[`.claude/docs/extension.md`](../.claude/docs/extension.md).
