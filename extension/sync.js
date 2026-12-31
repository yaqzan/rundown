// Your Watch Later and Rundown. While a YouTube page is open it sends new adds to Rundown, and how
// far you have played things, from your watch history (rundown/automark.py marks what you finished);
// the server says when a read is due and when it has read enough (rundown/wlsync.py). When
// you open the list itself, it takes off what you've finished and graded, and what you said Remove for.
// It tells YouTube you watched the ones you read (rundown/ytwatched.py). All of it uses the login the
// browser already has and plays nothing.
(() => {
  const LIST = 'WL';
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const tell = (ask, body) => chrome.runtime.sendMessage({ ask, body });
  let busy = false;

  class Refused extends Error {} // YouTube saying no: the server stays away for hours

  async function get(url, init) {
    // A redirect from here is YouTube's "are you a robot" page as far as we care.
    const r = await fetch(url, { credentials: 'include', redirect: 'manual', ...init });
    if (r.type === 'opaqueredirect' || r.status === 429 || r.status === 403) throw new Refused('YouTube refused the read');
    if (!r.ok) throw new Error('YouTube answered ' + r.status);
    return r;
  }

  const tokenIn = node => {
    if (!node || typeof node !== 'object') return null;
    if (typeof node.continuationCommand?.token === 'string') return node.continuationCommand.token;
    return Object.values(node).reduce((found, n) => found || tokenIn(n), null);
  };

  // Every video in one of YouTube's answers, in order, with how far it was played in per cent
  // (0: not at all), and the token for the next page.
  function played(data) {
    const seen = [];
    let next = null;
    (function walk(node) {
      if (Array.isArray(node)) return node.forEach(walk);
      if (!node || typeof node !== 'object') return;
      const now = node.lockupViewModel, old = node.videoRenderer || node.playlistVideoRenderer;
      const id = now ? /VIDEO$/.test(now.contentType) && now.contentId : old?.videoId;
      if (id) {
        const bar = /"(?:startPercent|percentDurationWatched)":(\d+)/.exec(JSON.stringify(now || old));
        seen.push([id, bar ? +bar[1] : 0]);
        return;
      }
      if (node.continuationItemRenderer || node.continuationItemViewModel) next = next || tokenIn(node);
      Object.values(node).forEach(walk);
    })(data);
    return { seen, next };
  }

  // The videos in the list's own rows, in order, and the token for the next 100. A row counts
  // only if its link plays it from this list, so a suggestion on the same page never does.
  function rows(data) {
    const ids = [];
    let next = null;
    const inList = node => JSON.stringify(node || '').includes('"playlistId":"' + LIST + '"');
    const idOf = item => {
      const old = item.playlistVideoRenderer, now = item.lockupViewModel;
      if (old) return inList(old.navigationEndpoint) ? old.videoId : null;
      if (now) return /VIDEO/.test(now.contentType) && inList(now.rendererContext) ? now.contentId : null;
      return null;
    };
    (function walk(node) {
      if (Array.isArray(node)) {
        const here = node.map(n => n && idOf(n)).filter(Boolean);
        if (here.length) {
          ids.push(...here);
          next = next || tokenIn(node.find(n => n.continuationItemRenderer || n.continuationItemViewModel));
          return;
        }
      }
      if (node && typeof node === 'object') Object.values(node).forEach(walk);
    })(data);
    return { ids, next };
  }

  // One of YouTube's own pages: what it was drawn from, and what signs a request for more of it.
  async function open(url) {
    const html = await (await get(url)).text();
    const data = /(?:var ytInitialData|window\["ytInitialData"\]) = (\{.*?\});<\/script>/s.exec(html);
    const set = name => (new RegExp('"' + name + '":"?([^",}]+)').exec(html) || [])[1];
    if (LIST === 'WL' && set('LOGGED_IN') !== 'true') throw new Error('you are not signed in to YouTube');
    if (!data) throw new Error("couldn't find the videos on YouTube's page");
    const you = {
      version: set('INNERTUBE_CLIENT_VERSION'),
      user: set('SESSION_INDEX') || '0',
      page: set('DELEGATED_SESSION_ID'), // a brand account
    };
    return { data: JSON.parse(data[1]), you };
  }
  async function first() {
    const { data, you } = await open('/playlist?list=' + LIST);
    return { ...rows(data), you };
  }

  // A request the page itself makes, signed the way the page signs it.
  async function ask(path, you, body) {
    const headers = { 'Content-Type': 'application/json' };
    const sid = /(?:^|; )(?:SAPISID|__Secure-3PAPISID)=([^;]+)/.exec(document.cookie);
    if (sid) {
      const at = Math.floor(Date.now() / 1000);
      const hash = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(at + ' ' + sid[1] + ' ' + location.origin));
      headers.Authorization = 'SAPISIDHASH ' + at + '_' + [...new Uint8Array(hash)].map(b => b.toString(16).padStart(2, '0')).join('');
      headers['X-Goog-AuthUser'] = you.user;
      if (you.page) headers['X-Goog-PageId'] = you.page;
    }
    const r = await get('/youtubei/v1/' + path + '?prettyPrint=false', {
      method: 'POST', headers,
      body: JSON.stringify({ context: { client: { clientName: 'WEB', clientVersion: you.version } }, ...body }),
    });
    return r.json();
  }

  // The next 100, as the page asks for them when you scroll.
  const further = (token, you) => ask('browse', you, { continuation: token });
  const more = async (token, you) => rows(await further(token, you));
  const pause = () => sleep(1500 + Math.random() * 2000);

  // Takes off the list what the server says to, one at a time, until it has nothing left to try.
  // One YouTube won't remove stays waiting and the rest go on; two in a row and it stops.
  async function clear() {
    let you = null, inARow = 0;
    const failed = new Set();
    while (inARow < 2) {
      const id = (await tell('leavingNext')).ids?.find(v => !failed.has(v));
      if (!id) return;
      you = you || (await first()).you;
      let gone = false;
      try {
        const said = await ask('browse/edit_playlist', you,
          { playlistId: LIST, actions: [{ action: 'ACTION_REMOVE_VIDEO_BY_VIDEO_ID', removedVideoId: id }] });
        gone = said.status === 'STATUS_SUCCEEDED';
      } catch (e) {
        if (e instanceof Refused) throw e;
      }
      if (!gone) { failed.add(id); inARow++; }
      else if (!(await tell('leavingDone', { id })).ok) return; // not noted: asking again would give the same one
      else inARow = 0;
      await sleep(1500 + Math.random() * 2000);
    }
  }

  // Returns who is signed in once the list read is taken: only then is this the library's account.
  async function read() {
    let page = await first();
    const ids = [], you = page.you;
    for (;;) {
      if (!page.ids.length) throw new Error('read no videos off the list');
      ids.push(...page.ids);
      const said = await tell('syncSend', { ids, end: !page.next });
      if (!said.more) return said.ok && you; // taken, or the server has noted why not
      await pause();
      page = await more(page.next, you);
    }
  }

  // The watch history from the top, until the server has reached what was there last time.
  async function history() {
    let { data, you } = await open('/feed/history');
    const all = [];
    for (let n = 1; ; n++) {
      const page = played(data);
      if (!all.length && !page.seen.length) throw new Error('read no videos off your watch history');
      all.push(...page.seen);
      // 40 pages is some 5000 videos newer than last time: give up on finding it, start from here.
      const said = await tell('syncWatched', { rows: all, end: !page.next || n === 40 });
      if (!said.more) return;
      await pause();
      data = await further(page.next, you);
    }
  }

  // Once: all of Watch Later, for what was watched before the history was being read.
  async function catchUp() {
    let { data, you } = await open('/playlist?list=' + LIST);
    const all = [];
    for (;;) {
      const list = rows(data), bar = new Map(played(data).seen);
      if (!list.ids.length) throw new Error('read no videos off the list'); // cut short: again next time
      all.push(...list.ids.map(id => [id, bar.get(id) || 0]));
      if (!list.next) break;
      await pause();
      data = await further(list.next, you);
    }
    await tell('syncWatched', { rows: all, end: true, catch_up: true });
  }

  // Tells YouTube a video was watched with the two reports its own player sends, at the video's end.
  // Nothing plays.
  const CPN = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_';
  async function report(id, you) {
    const html = await (await get('/watch?v=' + id)).text();
    const player = /var ytInitialPlayerResponse\s*=\s*(\{.*?\});(?:var |<\/script>)/s.exec(html);
    const said = player && JSON.parse(player[1]);
    if (/^(ERROR|UNPLAYABLE)$/.test(said?.playabilityStatus?.status)) return 'gone';
    const at = said?.playbackTracking;
    if (!at) throw new Error("couldn't find how to report it");
    const headers = { 'X-Goog-AuthUser': you.user };
    if (you.page) headers['X-Goog-PageId'] = you.page;
    const cpn = [...crypto.getRandomValues(new Uint8Array(16))].map(b => CPN[b & 63]).join('');
    for (const key of ['videostatsPlaybackUrl', 'videostatsWatchtimeUrl']) {
      const url = new URL(at[key].baseUrl);
      const end = String(Math.max(Number(url.searchParams.get('len') || 1.5) - 1, 0));
      const sent = { ver: '2', cpn, cmt: end, el: 'detailpage' };
      if (key === 'videostatsWatchtimeUrl') Object.assign(sent, { st: '0', et: end }); // the stretch watched
      for (const [name, value] of Object.entries(sent)) url.searchParams.set(name, value);
      await get(url.pathname + url.search, { headers }); // theirs is on s.youtube.com; ours answers the same
    }
  }

  // What the server says was read, then a look at the history for which of them landed.
  async function tellWatched(you) {
    const { ids } = await tell('youtubeNext');
    if (!ids?.length) return;
    const gone = [];
    for (const id of ids) {
      try { if (await report(id, you) === 'gone') gone.push(id); }
      catch (e) { if (e instanceof Refused) throw e; }
      await pause();
    }
    await sleep(5000);
    // A video opened to read its summary is in the history already, barely played: only a full bar counts.
    const { seen } = played((await open('/feed/history')).data);
    const there = new Set(seen.filter(([, percent]) => percent >= 80).map(([id]) => id));
    await tell('youtubeDone', { ids: ids.filter(id => there.has(id) || gone.includes(id)) });
  }

  async function look() {
    if (busy) return;
    busy = true;
    try {
      const said = await tell('syncDue');
      if (said.due) {
        try {
          const you = await read();
          if (you) { // not this library's list: its history isn't either
            await history();
            if (said.catch_up) await catchUp();
            await tellWatched(you);
          }
        }
        catch (e) { await tell('syncSend', { error: e.message, throttled: e instanceof Refused }); }
      }
    } catch (e) {
      clearInterval(timer); // the extension was reloaded: this copy of the script is done
    }
    busy = false;
  }

  // YouTube changes page without loading one, so look at the address: each arrival on the list, once.
  let at = '', clearing = false;
  async function arrived() {
    if (clearing || location.href === at) return;
    at = location.href;
    if (location.pathname !== '/playlist' || new URLSearchParams(location.search).get('list') !== LIST) return;
    clearing = true;
    try {
      try { await clear(); }
      catch (e) { // a refusal holds everything off for hours; anything else just stays under "to be removed"
        if (e instanceof Refused) await tell('syncSend', { error: e.message, throttled: true });
      }
    } catch (e) {
      clearInterval(watch); // the extension was reloaded: this copy of the script is done
    }
    clearing = false;
  }

  const timer = setInterval(look, 5 * 60 * 1000);
  const watch = setInterval(arrived, 1000);
  look();
  arrived();
})();
