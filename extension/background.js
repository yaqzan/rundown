// Talks to your own Rundown for content.js: a request made by the YouTube page itself is refused
// (server.py _own_device), one made here is let in.
const HERE = 'http://127.0.0.1:7778';
const TAILNET = 'http://rundown'; // ops/tailscale: redirects to its https .ts.net address
let base = null;

async function find() {
  for (const url of [HERE, TAILNET]) {
    try {
      const r = await fetch(url + '/api/health', { signal: AbortSignal.timeout(5000) });
      const { origin } = new URL(r.url);
      const ours = origin === HERE || /^https:\/\/[a-z0-9.-]+\.ts\.net$/.test(origin);
      if (ours && 'sample_data' in await r.json()) return origin;
    } catch (e) { /* not there: the next one */ }
  }
  return null;
}

// take: what to make of the answer.
async function call(path, body, take = r => r.json()) {
  try {
    base = base || await find();
    if (!base) throw new Error('not found');
    const r = await fetch(base + path, body && {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    return await take(r);
  } catch (e) {
    base = null;
    return { ok: false, error: 'away', message: "Can't reach Rundown. Is it running?" };
  }
}

// Fonts and audio: a message carries text only, so the bytes go to content.js as base64.
const file = path => call(path, undefined, async r => {
  if (!r.ok) return { ok: false, message: 'Rundown said ' + r.status + '.' };
  const bytes = new Uint8Array(await r.arrayBuffer());
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return { ok: true, data: btoa(text) };
});
const listening = (id, { long, voice }) => new URLSearchParams({ id, long, voice });

// With the video comes where the board is, for its "Rank it" link.
async function read(id) {
  const said = await call('/api/wl/video?id=' + id);
  return { ...said, base };
}

const ASKS = {
  run: id => call('/api/wl/run', { url: id }),
  state: id => call('/api/wl/run?id=' + id),
  read,
  opinion: id => call('/api/wl/opinion?id=' + id),            // Claude's take, if it has one
  askOpinion: id => call('/api/wl/opinion', { video_id: id }), // and writing one, only at the button
  long: id => call('/api/wl/long?id=' + id, undefined, async r => ({ ok: r.ok, text: await r.text() })),
  listen: (id, how) => call('/api/wl/listen?' + listening(id, how)),
  askListen: (id, { long, voice }) => call('/api/wl/listen', { video_id: id, long, voice }), // making the audio, at the button
  audio: (id, how) => file('/api/wl/audio?' + listening(id, how) + '&v=' + how.made),
  font: name => file('/static/fonts/' + name + '.woff2'),
  save: (id, { review }) => call('/api/wl/eval', { video_id: id, ...review }),
  syncDue: () => call('/api/wl/sync/due', {}), // sync.js: new adds on Watch Later
  syncSend: (id, body) => call('/api/wl/sync', body),
  syncWatched: (id, body) => call('/api/wl/sync/watched', body), // sync.js: how far videos were played
  auto: (id, { via }) => call('/api/wl/auto', { seen: { [id]: via } }), // content.js: a summary read to its end
  youtubeNext: () => call('/api/wl/youtube/next', {}), // sync.js: what was read, to count as watched
  youtubeDone: (id, body) => call('/api/wl/youtube/done', body),
  leavingNext: () => call('/api/wl/leaving/next'), // sync.js: finished and ranked, or said Remove for
  leavingDone: (id, body) => call('/api/wl/leaving/done', body),
};

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  ASKS[m.ask](m.id, m.body).then(reply);
  return true; // the answer comes later
});
