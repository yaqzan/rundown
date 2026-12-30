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

async function call(path, body) {
  try {
    base = base || await find();
    if (!base) throw new Error('not found');
    const r = await fetch(base + path, body && {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    return await r.json();
  } catch (e) {
    base = null;
    return { ok: false, error: 'away', message: "Can't reach Rundown. Is it running?" };
  }
}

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
  save: (id, { review }) => call('/api/wl/eval', { video_id: id, ...review }),
  syncDue: () => call('/api/wl/sync/due', {}), // sync.js: new adds on Watch Later
  syncSend: (id, body) => call('/api/wl/sync', body),
  syncWatched: (id, body) => call('/api/wl/sync/watched', body), // sync.js: how far videos were played
  auto: (id, { via }) => call('/api/wl/auto', { seen: { [id]: via } }), // content.js: a summary read to its end
  leavingNext: () => call('/api/wl/leaving/next'), // sync.js: finished and ranked, or said Remove for
  leavingDone: (id, body) => call('/api/wl/leaving/done', body),
};

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  ASKS[m.ask](m.id, m.body).then(reply);
  return true; // the answer comes later
});
