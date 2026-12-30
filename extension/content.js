// A Rundown button beside Subscribe. It runs the video through your own Rundown, the same as
// pasting its link there, and shows the summary above the comments, as the board's reader does.
// The look and the reader's behaviour are a copy of rundown/static/wl.html: a change there goes here too.
(() => {
  const EVERY = 5000;
  const SAYS = { none: 'Queued', fetching: 'Getting the transcript', writing: 'Writing the summary' };
  const LABEL = 'Rundown';

  // -- drawing: elements only, never HTML from a string -------------------------------
  function el(tag, props, ...kids) {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...kids.filter(k => k != null && k !== false && k !== ''));
    return e;
  }
  function attr(e, attrs) {
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    return e;
  }
  const svgEl = (name, attrs) => attr(document.createElementNS('http://www.w3.org/2000/svg', name), attrs);
  // An icon of ours: path data only. Its looks are the stylesheet's.
  function icon(d, kind = '', box = '0 0 24 24') {
    const svg = svgEl('svg', { viewBox: box, 'aria-hidden': 'true', ...(kind && { class: kind }) });
    svg.append(...[].concat(d).map(path => svgEl('path', { d: path })));
    return svg;
  }
  // Its own shadow root, so YouTube's styles and ours stay apart.
  function island(css) {
    const host = el('div'), root = host.attachShadow({ mode: 'open' });
    root.append(el('style', { textContent: css }));
    return { host, root };
  }
  const RESET = `
    * { box-sizing: border-box; margin: 0; }
    button { font: inherit; color: inherit; border: 0; cursor: pointer; }`;

  const pill = island(`
    :host { flex: none; margin-left: 8px; --paper: #F2F2F2; --ink: #0F0F0F; --grey: #606060; --line: #D9D9D9; --link: #A32620; }
    :host-context(html[dark]) { --paper: #1A1A1A; --ink: #E6E6E6; --grey: #A5A5A5; --line: #333; --link: #F08A82; }
    ${RESET}
    :focus-visible { outline: 2px solid var(--link); outline-offset: 2px; }
    button { display: flex; align-items: center; gap: 6px; height: 40px; padding: 0 16px; border: 1px solid transparent; border-radius: 20px; background: var(--paper); color: var(--ink); font: 500 14px/20px Roboto, Arial, sans-serif; white-space: nowrap; }
    button:hover { background: var(--line); }
    .made { background: var(--line); }
    .made:hover { border-color: var(--grey); }
    .new { background: none; border: 1px dashed var(--grey); color: var(--grey); }
    .new:hover { color: var(--ink); }`);
  const button = el('button', { type: 'button', textContent: LABEL, onclick: press });
  pill.root.append(button);

  // Before a press the button says which it will do: "made" opens the summary there is, "new" writes one.
  const ICONS = { made: 'M3 4h10M3 8h10M3 12h6', new: 'M8 3v10M3 8h10' };
  function face(label, kind = '', title = '') {
    button.className = kind;
    button.title = title;
    button.replaceChildren(label);
    if (!kind) return;
    const mark = icon(ICONS[kind], '', '0 0 16 16');
    for (const [k, v] of Object.entries({ width: 16, height: 16, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.6 })) mark.setAttribute(k, v);
    button.prepend(mark);
  }

  // The board's YouTube-grey colours (wl.html), and a light set for a light YouTube. The fonts are the board's
  // own copies under names of ours: a face called Roboto would replace YouTube's on its whole page.
  const panel = island(`
    :host { display: block; margin: 0 0 24px; scroll-margin-top: 72px; container-type: inline-size;
      color-scheme: light;
      --ground: #FFF; --paper: #F4F4F4; --raised: #EBEBEB; --ink: #0F0F0F; --grey: #5C5C5C; --line: #DDD; --edge: #8A8A8A; --seg: #D6D6D6; --fill: #0F0F0F; --onfill: #FFF; --red: #C8322B; --onred: #FFF5F0; --red-text: #A32620; --shadow: #0003;
      --serif: 'Rundown Serif', 'Source Serif 4', Georgia, 'Times New Roman', serif;
      --sans: 'Rundown Roboto', Roboto, 'Helvetica Neue', Arial, sans-serif; }
    :host-context(html[dark]) { color-scheme: dark;
      --ground: #0F0F0F; --paper: #1A1A1A; --raised: #272727; --ink: #E6E6E6; --grey: #A5A5A5; --line: #2A2A2A; --edge: #757575; --seg: #3A3A3A; --fill: #D4D4D4; --onfill: #141414; --red-text: #F08A82; --shadow: #0009; }
    ${RESET}
    button, select { font: inherit; color: inherit; }
    a { color: var(--red-text); }
    a:hover { color: var(--ink); }
    :focus-visible { outline: 3px solid var(--red-text); outline-offset: 2px; }
    .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
    .card { padding: 16px 28px 24px; border: 1px solid var(--line); border-radius: 12px; background: var(--ground); color: var(--ink); font: 400 16px/1.45 var(--sans); letter-spacing: normal; text-align: left; -webkit-font-smoothing: antialiased; overflow-wrap: break-word; }
    .in { max-width: 760px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
    @container (max-width: 640px) { .card { padding: 12px 16px 18px; } .verdict .sep { display: none; } }

    /* the row on top: Hide, and the grade as the board's list shows it */
    .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .hide { height: 36px; padding: 0 16px; border: 1px solid transparent; border-radius: 20px; background: var(--raised); font-size: 15px; font-weight: 600; }
    .hide:hover { border-color: var(--edge); }
    .gbox { display: inline-grid; place-items: center; width: 36px; height: 36px; margin-right: 2px; border-radius: 9px; font-size: 18px; line-height: 1; font-weight: 700; }
    .g-S { background: var(--red); color: var(--onred); }
    .g-A { background: var(--fill); color: var(--onfill); }
    .g-B { box-shadow: inset 0 0 0 2px var(--fill); }
    .g-C, .g-D { box-shadow: inset 0 0 0 1.5px var(--edge); color: var(--grey); }
    .gbox.own { outline: 2px solid var(--ink); outline-offset: 2px; }

    .bar { display: flex; align-items: center; gap: 14px; }
    .says { flex: 1; min-width: 0; font-size: 15px; color: var(--grey); }
    .says strong { display: block; font-size: 17px; color: var(--ink); }
    .dim { color: var(--grey); font-size: 15px; }
    .status { font-size: 15px; color: var(--red-text); font-weight: 600; }
    .status:empty { display: none; }

    .lede { font: italic 400 23px/1.4 var(--serif); color: var(--fill); text-wrap: pretty; }
    .readmeta { position: relative; display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 15px; color: var(--grey); }
    .marks { display: flex; flex: none; margin: -3px -5px; }
    .marks .tip { display: grid; place-items: center; width: 26px; height: 26px; padding: 0; text-decoration: none; }
    .marks svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
    .readmeta .tip .pop { left: auto; right: 0; top: calc(100% + 6px); padding: 6px 11px; font-size: 14px; }

    .verdict { position: relative; display: flex; align-items: center; gap: 16px; }
    .verdict strong { display: block; font-size: 21px; line-height: 1.3; font-variant-numeric: tabular-nums; }
    .verdict p { display: flex; flex-wrap: wrap; align-items: center; column-gap: 12px; font-size: 14.5px; color: var(--grey); }
    .verdict strong span { white-space: nowrap; }
    .wayicons { display: flex; flex: none; }
    .wayicon { flex: none; width: 56px; height: 56px; border-radius: 50%; background: var(--fill); color: var(--onfill); display: flex; align-items: center; justify-content: center; }
    .wayicon + .wayicon { margin-left: -12px; box-shadow: 0 0 0 3px var(--ground); }
    .wayicon svg { width: 26px; height: 26px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
    .wayicon svg.play { fill: currentColor; stroke-width: 1.5; }
    .verdict .copy { display: inline-grid; place-items: center; width: 32px; height: 32px; margin: -8px 0 -8px 4px; padding: 0; vertical-align: middle; text-decoration: none; cursor: pointer; color: var(--grey); }
    .verdict .copy svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .verdict .copy .pop { font-weight: 400; white-space: nowrap; }
    .say { display: inline-flex; align-items: center; }
    .tip { padding: 2px 0; border: 0; background: none; color: inherit; font: inherit; text-decoration: underline dotted; text-underline-offset: 4px; cursor: help; }
    .tip .pop { display: none; position: absolute; left: 0; top: calc(100% + 8px); z-index: 5; width: max-content; max-width: min(460px, 100%); padding: 11px 14px; border-radius: 10px; background: var(--raised); border: 1px solid var(--edge); color: var(--ink); font-size: 15px; line-height: 1.45; text-align: left; box-shadow: 0 8px 24px var(--shadow); }
    .tip:focus-visible .pop { display: block; }
    @media (hover: hover) { .tip:hover { color: var(--ink); } .tip:hover .pop { display: block; } }
    @media (hover: none) { .tip.open .pop { display: block; } }

    /* Short or long, and the summary read aloud */
    .lengths { display: flex; gap: 18px; margin-bottom: -6px; font-size: 15px; }
    .lengths button { min-height: 44px; padding: 0; background: none; color: var(--grey); font-variant-numeric: tabular-nums; }
    .lengths button:hover { color: var(--ink); }
    .lengths button[aria-pressed="true"] { color: var(--ink); font-weight: 700; box-shadow: inset 0 -2px 0 var(--fill); }
    .listen:empty { display: none; }
    .listen > .big { align-self: flex-start; }
    .listen { display: flex; flex-direction: column; align-items: stretch; gap: 8px; }
    .player-audio { display: flex; align-items: center; gap: 10px; }
    .player-audio audio { flex: 1; min-width: 0; height: 40px; }
    .speed, .voice { flex: none; min-width: 58px; height: 40px; border: 0; border-radius: 20px; background: var(--raised); font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums; }
    .player-audio .voice { max-width: 104px; padding: 0 8px; cursor: pointer; }

    /* The summary, set like a magazine */
    .story { padding-top: 22px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 22px; font: 400 20px/1.66 var(--serif); overflow-wrap: break-word; }
    .story p { text-wrap: pretty; }
    .eos { height: 1px; margin-top: -16px; } /* where the summary ends */
    .story .opener { font-size: 26px; line-height: 1.48; }
    .aside h3 { margin-bottom: 2px; font-size: 21px; text-wrap: balance; }
    .story h3, .story h4 { font: 700 19px/1.3 var(--sans); }
    .chapters { font: 400 15.5px/1.35 var(--sans); }
    .chapters button { display: flex; align-items: center; gap: 14px; width: 100%; min-height: 44px; padding: 6px 0; border-bottom: 1px solid var(--line); background: none; text-align: left; }
    .chapters button:hover span { text-decoration: underline; text-underline-offset: 3px; }
    .chapters i { flex: none; margin-left: auto; font-style: normal; color: var(--grey); font-variant-numeric: tabular-nums; }
    .chapters .here span { font-weight: 700; }
    .story h4.chapter { margin-top: 26px; font-size: 25px; line-height: 1.25; text-wrap: balance; scroll-margin-top: 72px; }
    .story ul { padding-left: 22px; }
    .story ol { padding-left: 2em; }
    .story ol li + li { margin-top: 10px; }
    .story ol.tall li + li { margin-top: 24px; }
    .story ol.tall li > strong:first-child { display: block; margin-bottom: 4px; font: 700 19px/1.4 var(--sans); text-wrap: balance; }
    .story ol li::marker { font: 700 17px var(--sans); color: var(--grey); }
    .story code { font: 16px ui-monospace, Consolas, monospace; }
    .partchip { height: 26px; padding: 0 9px; border: 0; border-radius: 6px; background: var(--fill); color: var(--onfill); font: 700 14px var(--sans); white-space: nowrap; font-variant-numeric: tabular-nums; }
    .partchip:hover { filter: brightness(1.12); }
    .still { margin: 6px 0 0; }
    .still img { display: block; width: 100%; aspect-ratio: 16/9; object-fit: cover; border-radius: 12px; background: var(--raised); }
    :host-context(html[dark]) .still img { filter: brightness(.9); }
    .still button { display: inline-flex; align-items: center; gap: 7px; min-height: 44px; padding: 0; background: none; color: var(--grey); font: 400 15px var(--sans); font-variant-numeric: tabular-nums; }
    .still button:hover { color: var(--ink); }
    .still svg { width: 17px; height: 17px; fill: currentColor; }
    .aside { margin-top: 10px; padding: 24px 28px 18px; border-radius: 14px; background: var(--raised); display: flex; flex-direction: column; gap: 10px; font-size: 19px; line-height: 1.6; }
    .aside::before { content: ""; width: 38px; height: 6px; margin-bottom: 6px; background: radial-gradient(circle at 3px 3px, var(--fill) 3px, transparent 3.5px) 0 0 / 16px 6px; }
    .story .sources { font: 400 14.5px/2 var(--sans); color: var(--grey); }
    .see { margin-top: 10px; font: 400 15.5px/1.5 var(--sans); color: var(--grey); }
    .see h3 { margin-bottom: 8px; color: var(--ink); }
    .story .see ul { list-style: none; margin-top: 14px; padding: 0; }
    .see li { position: relative; display: grid; grid-template-columns: 66px minmax(0, 1fr); gap: 0 14px; align-items: start; padding: 14px 0; border-top: 1px solid var(--line); }
    .see li strong { display: block; margin-bottom: 2px; font-size: 16.5px; line-height: 1.35; color: var(--ink); }
    .see .partchip { width: 66px; height: 30px; padding: 0; border-radius: 8px; font-size: 15px; }
    .see .partchip:hover { filter: none; } /* a filter would shrink the row's click area to the chip */
    .see .partchip::after { content: ""; position: absolute; inset: 0; } /* the whole row plays it */
    @media (hover: hover) { .see li:hover strong { text-decoration: underline; text-underline-offset: 3px; } }

    /* Claude's take, the meters and your review */
    .opinion { display: flex; flex-direction: column; align-items: flex-start; gap: 10px; }
    .said { align-self: stretch; padding-top: 22px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 18px; font: 400 20px/1.66 var(--serif); overflow-wrap: break-word; }
    .said p { text-wrap: pretty; }
    .said h3 { font: 700 19px/1.3 var(--sans); }
    .said .sources { font: 400 14.5px/2 var(--sans); color: var(--grey); }
    .meters { display: flex; flex-wrap: wrap; gap: 16px; }
    .meters:empty { display: none; }
    .meter { flex: 1 1 90px; display: flex; flex-direction: column; gap: 7px; font-size: 15px; }
    .meter b { font-weight: 700; }
    .segs { display: flex; gap: 3px; }
    .segs i { flex: 1; height: 6px; border-radius: 3px; background: var(--seg); }
    .segs i.f { background: var(--fill); }
    .segs i.h { background: linear-gradient(90deg, var(--fill) 50%, var(--seg) 50%); }
    .review { display: flex; flex-direction: column; gap: 18px; padding: 18px; border-radius: 12px; background: var(--paper); }
    .field { display: flex; flex-direction: column; gap: 6px; font-size: 15px; }
    .pick { display: flex; flex-wrap: wrap; gap: 6px; }
    .pick button { flex: 1 1 44px; min-height: 44px; padding: 6px 8px; border: 1px solid var(--edge); border-radius: 9px; background: transparent; font-weight: 600; font-size: 15px; }
    .pick button:hover { border-color: var(--ink); }
    .pick button[aria-pressed="true"] { background: var(--fill); border-color: var(--fill); color: var(--onfill); }
    .gradehead { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; font-size: 15px; }
    .gradehead strong { font-size: 17px; font-weight: 700; }
    .gradehead span { color: var(--grey); text-align: right; }
    .standing:empty { display: none; }
    .standing { margin-top: 8px; }
    .rankline { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 18px; font-size: 15px; }
    .big { height: 46px; padding: 0 20px; border: 1px solid transparent; border-radius: 23px; background: var(--raised); font-size: 16px; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 10px; white-space: nowrap; text-decoration: none; }
    a.big, a.big:hover { color: var(--ink); }
    .big:hover { border-color: var(--edge); }
    .big:disabled { opacity: .55; cursor: default; }
    .big.primary { background: var(--fill); color: var(--onfill); }
    .linkbtn { padding: 6px 0; background: none; color: var(--red-text); font-size: 15px; font-weight: 600; text-decoration: underline; text-underline-offset: 3px; }
    a.linkbtn:hover { color: var(--ink); }
    .acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 20px; }`);
  const box = el('div', { className: 'in' });
  panel.root.append(el('div', { className: 'card' }, box));
  // A tap opens a tooltip and the next tap anywhere closes it (a phone has no hover).
  panel.root.addEventListener('click', e => {
    const tip = e.target.closest?.('.tip'), was = tip && tip.classList.contains('open');
    panel.root.querySelectorAll('.tip.open').forEach(x => x.classList.remove('open'));
    if (tip && !was) tip.classList.add('open');
  });

  // YouTube takes a key pressed in here for one of its own shortcuts (Space would play the video, not press Listen).
  for (const type of ['keydown', 'keyup', 'keypress']) panel.root.addEventListener(type, e => e.stopPropagation());

  // -- fonts: the board's, brought over by background.js --------------------------------
  // A page's address can't be used for them (the server is not YouTube's site), so they arrive as bytes.
  const LATIN = 'U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD';
  const EXT = 'U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, U+2113, U+2C60-2C7F, U+A720-A7FF';
  const FONTS = [['Roboto', 'roboto', '400 700', 'normal', LATIN], ['Roboto', 'roboto-ext', '400 700', 'normal', EXT],
    ['Serif', 'serif', '400 700', 'normal', LATIN], ['Serif', 'serif-ext', '400 700', 'normal', EXT],
    ['Serif', 'serif-italic', '400', 'italic', LATIN], ['Serif', 'serif-italic-ext', '400', 'italic', EXT]];
  const bytes = data => Uint8Array.from(atob(data), c => c.charCodeAt(0));
  const fonts = new Map(); // file -> being fetched or there
  function loadFonts() {
    for (const [name, file, weight, style, unicodeRange] of FONTS) {
      if (fonts.has(file)) continue;
      fonts.set(file, ask('font', file).then(got => {
        if (!got.ok) { fonts.delete(file); return; } // the page's own fonts meanwhile; asked again next time
        const font = new FontFace('Rundown ' + name, bytes(got.data), { weight, style, unicodeRange });
        document.fonts.add(font);
        return font.load();
      }).catch(() => fonts.delete(file)));
    }
  }

  // -- the summary file (markdown) ----------------------------------------------------
  function fmtLength(s) {
    const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), two = n => String(n).padStart(2, '0');
    return (h ? h + ':' + two(m) : m) + ':' + two(Math.floor(s % 60));
  }
  const seconds = t => t.split(':').reduce((n, x) => n * 60 + +x, 0);
  const partRange = p => fmtLength(p.start) + ' to ' + fmtLength(p.end);

  const INLINE = /`?\[(\d+:[\d:]+)\s*[-–]\s*\d+:[\d:]+\]`?(?!\()|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*/g;
  function inline(text, parts) {
    const out = [];
    let at = 0;
    for (const m of text.matchAll(INLINE)) {
      out.push(text.slice(at, m.index));
      at = m.index + m[0].length;
      if (m[1]) {
        const p = parts.find(x => x.start === seconds(m[1])); // only a part the server passed is a button
        out.push(p ? el('button', { type: 'button', className: 'partchip', title: p.why, onclick: () => playPart(p) }, partRange(p)) : m[0]);
      } else if (m[2]) out.push(el('code', {}, m[2]));
      else if (m[3]) out.push(/^https?:\/\//i.test(m[4]) ? el('a', { href: m[4], target: '_blank', rel: 'noopener' }, ...inline(m[3], parts)) : m[3]);
      else if (m[5]) out.push(el('strong', {}, ...inline(m[5], parts)));
      else out.push(el('em', {}, ...inline(m[6], parts)));
    }
    return [...out, text.slice(at)];
  }
  // What to read: without the title line on top and the RATINGS data at the end (the last ```json
  // block, as in server.py).
  function body(raw) {
    const end = Math.max(raw.lastIndexOf('\n```json'), 0) || raw.length;
    return raw.slice(0, end).trimEnd().replace(/\n(#+ *|\*\*)RATINGS(\*\*)?$/i, '').replace(/^\*\*[^*]+\*\*[^\n]*\n+/, '');
  }
  // A paragraph over this many words is cut in two at the end of a sentence, as near the middle as it goes.
  const LONG = 85;
  function shortParagraphs(md) {
    const words = s => s.split(/\s+/).length;
    const cut = p => {
      if (words(p) <= LONG || /^\s*([-#>|`]|\*\*|\d+\. \*\*)/.test(p)) return p;
      const ends = /([\w%’')\]]+)[.!?]+["”’)*]*\s+(?=["“‘(*]*[A-Z0-9])/g;
      let m, best = 0;
      while ((m = ends.exec(p))) {
        const at = m.index + m[0].length;
        if (/^(?:[A-Z]|Mrs?|Ms|Dr|St|vs|Jr|Sr|Inc|Ltd|Prof|Gen|Sgt|Capt|Lt|Col|No|Mt|etc)$/.test(m[1]) || p.slice(0, at).split('*').length % 2 === 0 || p.slice(0, at).split('**').length % 2 === 0) continue;
        if (Math.abs(at - p.length / 2) < Math.abs(best - p.length / 2)) best = at;
      }
      if (words(p.slice(0, best)) < 20 || words(p.slice(best)) < 20) return p;
      return cut(p.slice(0, best).trim()) + '\n\n' + cut(p.slice(best).trim());
    };
    return md.split(/\n{2,}/).map(cut).join('\n\n');
  }
  function story(md, parts) {
    const out = [];
    let open = null; // the paragraph or list the next line may belong to
    for (const line of md.split('\n').map(l => l.trim())) {
      const hash = /^(#{1,6})\s+(.*)$/.exec(line), bold = /^\*\*([^*]+)\*\*$/.exec(line);
      const item = /^[-*]\s+(.*)$/.exec(line), entry = /^(\d{1,4})\. (\*\*[^*]+\*\*.*)$/.exec(line);
      if (!line) open = null;
      else if (hash || bold) { // "##" is a chapter of the long version
        out.push(el(hash ? 'h' + Math.min(hash[1].length + 2, 6) : 'h3', {}, ...inline(hash ? hash[2] : bold[1], parts)));
        open = null;
      }
      else if (item) {
        if (!open || open.tagName !== 'UL') out.push(open = el('ul'));
        open.append(el('li', {}, ...inline(item[1], parts)));
      } else if (entry) { // a numbered summary
        if (!open || open.tagName !== 'OL') out.push(open = el('ol'));
        open.append(el('li', { value: +entry[1] }, ...inline(entry[2], parts)));
        open.className = open.children.length <= 25 ? 'tall' : ''; // a long list is one line each
      } else if (open) (open.lastElementChild && open.tagName === 'UL' ? open.lastElementChild : open).append(' ', ...inline(line, parts));
      else out.push(open = el('p', {}, ...inline(line, parts)));
    }
    return out;
  }

  // The summary laid out (setStory in wl.html): opening larger, "One more thing" on its own ground and, where there
  // is something to see, three stills between the paragraphs and the parts to watch as rows at the end.
  function setStory(into, v) {
    const heads = [...into.querySelectorAll('h3')], find = re => heads.find(h => re.test(h.textContent.trim()));
    const under = h => { const out = []; for (let n = h && h.nextElementSibling; n && n.tagName !== 'H3'; n = n.nextElementSibling) out.push(n); return out; };
    const wrap = (h, cls) => { const rest = under(h); return el('section', { className: cls }, h, ...rest); }; // takes them out
    const text = [];
    for (let n = into.firstElementChild; n && n.tagName !== 'H3'; n = n.nextElementSibling) if (n.tagName === 'P') text.push(n);
    if (text.length > 1 || text.length && into.querySelector('ol')) text[0].className = 'opener';

    const parts = find(/^worth watching yourself$/i), see = parts && wrap(parts, 'see');
    const more = find(/^one more thing(:|$)/i);
    if (more) {
      const s = wrap(more, 'aside'), last = s.lastElementChild;
      const own = more.textContent.split(/:\s*/).slice(1).join(': ').trim();
      more.className = own ? '' : 'sr'; // not written yet: still a heading for a screen reader
      more.textContent = own || 'Beyond the video';
      if (/^sources?:/i.test(last.textContent)) last.className = 'sources';
      into.append(s);
    }
    // Judged to show nothing: no parts and no stills. Watched whole: stills, no parts.
    const nothing = !!(v.post && v.post.watch_need === 'unnecessary');
    if (see && !nothing && !(v.post && v.post.watch_whole)) {
      see.firstElementChild.textContent = mustWatch(v) ? 'If you only watch some of it' : 'If you want to see it';
      see.querySelectorAll('li').forEach(li => {
        const chip = li.querySelector('.partchip');
        if (!chip) { // a time the server didn't trust
          li.style.display = 'block';
          if (li.firstChild?.nodeType === 3) li.firstChild.textContent = li.firstChild.textContent.replace(/^\s*`?\[[\d:\s–-]+\]`?\s*/, '');
          return;
        }
        chip.setAttribute('aria-label', 'Play ' + chip.textContent);
        chip.textContent = chip.textContent.split(' ')[0];
        const name = li.querySelector('strong');
        if (name) name.textContent = name.textContent.replace(/\.$/, '');
        chip.remove();
        const rest = el('div', {}, ...li.childNodes);
        li.append(chip, rest);
      });
      into.append(see);
    }
    if (!nothing && v.duration_s > 0) [1, 2, 3].map(k => [k, Math.floor(text.length * k / 4)])
      .filter(([, at], i, all) => at > 0 && all.findIndex(x => x[1] === at) === i).forEach(([k, at]) => text[at - 1].after(stillEl(v, k)));
  }
  // YouTube keeps a frame from about a quarter, half and three quarters of the way through. A missing size
  // comes back as a tiny grey picture, not as an error.
  function stillEl(v, k) {
    const at = Math.round(v.duration_s * k / 4), base = 'https://i.ytimg.com/vi/' + encodeURIComponent(v.id) + '/';
    const img = el('img', { alt: '', loading: 'lazy' });
    const fig = el('figure', { className: 'still' }, img,
      el('button', { type: 'button', onclick: () => playFrom(at) }, icon('M8 5.500v13l11-6.500z'), 'Play from ' + fmtLength(at)));
    const missing = () => { if (img.src.includes('/maxres')) img.src = base + 'hq' + k + '.jpg'; else fig.remove(); };
    img.onerror = missing;
    img.onload = () => { if (img.naturalWidth <= 120) missing(); };
    img.src = base + 'maxres' + k + '.jpg';
    return fig;
  }

  // -- the video on the page ------------------------------------------------------------
  const PLAYER = '#movie_player video';
  const theVideo = () => document.querySelector(PLAYER);
  const adShowing = () => !!document.querySelector('#movie_player.ad-showing');
  let part = null; // the one playing, until it ends or they go somewhere else in the video
  function playPart(p) { jump(p.start, { start: p.start, end: p.end, begun: false }); } // stops at its end
  function playFrom(at) { jump(at, null); }
  function jump(at, then) {
    window.scrollTo({ top: 0, behavior: 'smooth' });
    part = then;
    seek(at, video);
  }
  let waiting; // the last time asked for wins
  function seek(at, id) {
    clearTimeout(waiting);
    if (id !== video) return;
    // An ad plays in the same element: the jump waits until it is over.
    if (adShowing()) { waiting = setTimeout(seek, 500, at, id); return; }
    const player = theVideo();
    player.currentTime = at;
    player.play().catch(() => {}); // another video was opened meanwhile
  }
  // Media events don't bubble: caught on the way down.
  document.addEventListener('timeupdate', e => {
    if (!part || !e.target.matches?.(PLAYER) || adShowing()) return;
    const at = e.target.currentTime;
    if (!part.begun) { part.begun = Math.abs(at - part.start) < 3; return; } // reports from before the jump
    if (at >= part.end && at < part.end + 3) {
      if (!part.done) e.target.pause();
      part.done = true;
    } else if (at < part.start - 30 || at >= part.end) part = null; // they moved on by themselves
  }, true);
  document.addEventListener('play', e => {
    if (!e.target.matches?.(PLAYER)) return; // not the previews beside it
    if (playing) playing.audio.pause(); // one thing sounds at a time
    if (part && part.done) part = null; // paused at its end: playing on from here is just watching
  }, true);

  // -- Listen: the summary read aloud, as on the board ----------------------------------
  let playing = null; // {key, node, audio}
  let listenTimer;
  const SPEEDS = [1, 1.25, 1.5, 1.75];
  const voiceName = id => { const n = id.split('_')[1] || id; return n[0].toUpperCase() + n.slice(1); }; // af_bella: Bella
  const kept = (name, otherwise) => { try { return JSON.parse(localStorage.getItem(name)) || otherwise; } catch (e) { return otherwise; } };
  const keep = (name, value) => { try { localStorage.setItem(name, JSON.stringify(value)); } catch (e) { /* storage blocked */ } };
  const big = (text, onclick) => el('button', { type: 'button', className: 'big', onclick }, text);
  const line = text => el('p', { className: 'dim', role: 'status' }, text);
  function stopListening() {
    clearTimeout(listenTimer);
    if (!playing) return;
    const { audio } = playing;
    playing = null;
    audio.pause();
    if (audio.src) URL.revokeObjectURL(audio.src);
  }
  function showListen(v, holder) {
    const long = longPicked(v), key = v.id + (long ? ' long' : '');
    if (playing && playing.key === key) { holder.replaceChildren(playing.node); return; }
    stopListening();
    holder.replaceChildren();
    delete holder.dataset.waiting;
    askListen(v, long, false, holder);
  }
  async function askListen(v, long, make, holder) {
    clearTimeout(listenTimer);
    const here = () => box.contains(holder) && v.id === video && long === longPicked(v);
    const key = v.id + (long ? ' long' : '');
    const got = await ask(make ? 'askListen' : 'listen', v.id, { long, voice: kept('rundown-voice', '') });
    const j = got.ok ? got : { state: !make && got.error === 'away' ? 'unreachable' : 'failed', message: got.message };
    if (!here()) return; // another video, or the other length, meanwhile
    if (j.state === 'done') {
      // Asked for just now: the player appears. Kept from before: a button first, and its press starts the sound.
      const open = () => play(v, long, j, holder);
      if (make || holder.dataset.waiting === key) open(); else holder.replaceChildren(big('Listen', open));
      delete holder.dataset.waiting;
    } else if (j.state === 'making' || j.state === 'unreachable' && holder.dataset.waiting === key) {
      if (j.state === 'making') { holder.dataset.waiting = key; holder.replaceChildren(line('Making the audio. About half a minute.')); }
      listenTimer = setTimeout(askListen, 3000, v, long, false, holder);
    } else if (j.state === 'failed') holder.replaceChildren(line(j.message || 'The audio didn’t come out.'), big('Try again', () => askListen(v, long, true, holder)));
    else if (j.state === 'none' || j.state === 'unreachable') holder.replaceChildren(big('Listen', () => askListen(v, long, true, holder)));
    else holder.replaceChildren(); // unavailable: no voice on this computer
  }
  // The MP3 comes through background.js, as the fonts do, and plays from memory.
  async function play(v, long, j, holder) {
    stopListening();
    const audio = el('audio', { controls: true, preload: 'auto' });
    const speed = el('button', { type: 'button', className: 'speed' });
    const node = el('div', { className: 'player-audio' }, audio, speed);
    let rate = SPEEDS.includes(kept('rundown-speed', 1)) ? kept('rundown-speed', 1) : 1;
    const paint = () => { speed.textContent = rate + '×'; speed.setAttribute('aria-label', 'Speed ' + rate); audio.playbackRate = audio.defaultPlaybackRate = rate; };
    speed.onclick = () => { rate = SPEEDS[(SPEEDS.indexOf(rate) + 1) % SPEEDS.length]; keep('rundown-speed', rate); paint(); };
    // How far in, as a share of it: another voice takes a different time over the same words.
    const where = v.id + (long ? ' long' : '');
    let noted = 0;
    audio.addEventListener('loadedmetadata', () => {
      const at = kept('rundown-listened', {})[where] * audio.duration;
      if (at && at < audio.duration - 5) audio.currentTime = at;
      paint();
    });
    audio.addEventListener('timeupdate', () => {
      if (Math.abs(audio.currentTime - noted) < 3 || !audio.duration) return;
      noted = audio.currentTime;
      keep('rundown-listened', { ...kept('rundown-listened', {}), [where]: noted / audio.duration });
    });
    audio.addEventListener('ended', () => { const all = kept('rundown-listened', {}); delete all[where]; keep('rundown-listened', all); });
    audio.addEventListener('play', () => theVideo()?.pause()); // one thing sounds at a time
    paint();
    if (j.voices.length > 1) {
      const pick = el('select', { className: 'voice', ariaLabel: 'Voice' }, ...j.voices.map(id => new Option(voiceName(id), id, false, id === j.voice)));
      pick.onchange = () => { keep('rundown-voice', pick.value); stopListening(); holder.replaceChildren(); askListen(v, long, true, holder); };
      node.append(pick);
    }
    playing = { key: where, node, audio };
    holder.replaceChildren(node);
    const got = await ask('audio', v.id, { long, voice: j.voice, made: j.made });
    if (!playing || playing.audio !== audio) return; // left, or another take was asked for
    if (!got.ok) {
      stopListening();
      holder.replaceChildren(line(got.message || 'The audio didn’t arrive.'), big('Try again', () => askListen(v, long, true, holder))); // the summary was written again since: made anew
      return;
    }
    audio.src = URL.createObjectURL(new Blob([bytes(got.data)], { type: 'audio/mpeg' }));
    audio.play().catch(() => {}); // the browser may want the tap on the player itself
  }

  // -- short or long, and the long one's chapters ---------------------------------------
  // The long one opens. {id: chapter} in it; below 0 = you picked the short one, -1 - chapter.
  const places = kept('rundown-wl-places', {});
  function setPlace(id, n) { places[id] = n; keep('rundown-wl-places', places); }
  const longPicked = v => !!v.long_min && !(places[v.id] < 0);
  let chapterWatch = null;
  function setChapters(into, id) {
    const heads = [...into.querySelectorAll('h4')];
    if (heads.length < 2) return;
    const at = places[id] || 0;
    const nav = attr(el('nav', { className: 'chapters' }), { 'aria-label': 'Chapters' });
    heads.forEach((h, k) => {
      let words = 0;
      for (let n = h.nextElementSibling; n && !/^(H[34]|SECTION)$/.test(n.tagName); n = n.nextElementSibling) words += n.textContent.split(/\s+/).length;
      h.className = 'chapter';
      const here = at && k === at;
      nav.append(el('button', { type: 'button', className: here ? 'here' : '', onclick: () => h.scrollIntoView({ behavior: 'smooth' }) },
        el('span', {}, h.textContent), el('i', {}, (here ? 'you were here · ' : '') + Math.max(1, Math.round(words / 230)) + ' min')));
    });
    into.prepend(nav);
    // The first heading is in sight whenever the page opens, so it never counts as a place.
    chapterWatch = new IntersectionObserver(seen => seen.forEach(e => {
      const k = heads.indexOf(e.target);
      if (e.isIntersecting && k > 0 && video === id) setPlace(id, k);
    }), { rootMargin: '0px 0px -50% 0px' });
    heads.forEach(h => chapterWatch.observe(h));
  }
  function stopChapters() { if (chapterWatch) chapterWatch.disconnect(); chapterWatch = null; }

  // -- what the panel shows -----------------------------------------------------------
  function hide() { run = null; repaint = () => {}; part = null; stopReading(); stopListening(); stopChapters(); sendAll(); panel.host.remove(); box.replaceChildren(); rest(); peek(); }
  // Nothing shown: what a press would do, or word of a review that didn't save. It goes up again at the next press or leaving.
  function rest() {
    const lost = [...drafts.values()].find(d => d.why);
    if (lost) face('Review not saved', '', lost.title + ': ' + lost.why);
    else if (known === 'done') face(LABEL, 'made', 'Show the summary');
    else if (known === 'none' || known === 'failed') face(LABEL, 'new', 'Write a summary (about a minute)');
    else if (known) face(SAYS[known] + '…');
    else face(LABEL); // not heard from the server
  }
  // Ask whether this video has a summary, without starting one.
  async function peek() {
    clearTimeout(peeking);
    const id = video;
    if (!id) return;
    const said = await ask('state', id);
    if (id !== video || run) return;
    known = said.ok ? said.jobs[0].state : null;
    rest();
    if (known === 'writing' || known === 'fetching') peeking = setTimeout(peek, EVERY);
  }
  function show(label, ...what) {
    face(label);
    box.replaceChildren(...what.filter(Boolean));
    place();
  }
  const hideButton = () => el('button', { type: 'button', className: 'hide', onclick: hide }, 'Hide');
  function bar(says, again) {
    return el('div', { className: 'bar' }, el('div', { className: 'says', role: 'status' }, ...says), again, hideButton());
  }
  function working(text) { show(text + '…', bar([text + '… You can carry on, it shows up here.'])); }
  function failed(why) {
    show('No summary', bar([el('strong', {}, 'No summary'), why], big('Try again', start)));
  }
  // -- read to the end: marked without a press (rundown/automark.py; wl.html has the same) --
  let stopReading = () => {};
  // Read: its end was on screen, and the summary was on screen half the time reading it takes.
  function whenRead(parts, end, done) {
    stopReading();
    const words = parts.map(e => e.textContent).join(' ').split(/\s+/).length;
    const need = Math.max(20, Math.round(words / 230 * 30)), inView = new Set();
    let reached = false, seconds = 0;
    const seen = new IntersectionObserver(all => all.forEach(e => {
      if (e.isIntersecting) inView.add(e.target); else inView.delete(e.target);
      if (e.isIntersecting && e.target === end) reached = true;
    }));
    [...parts, end].forEach(e => seen.observe(e));
    const tick = setInterval(() => {
      if (document.hidden || !inView.size) return;
      if (++seconds >= need && reached) { stopReading(); done(); }
    }, 1000);
    stopReading = () => { clearInterval(tick); seen.disconnect(); };
  }
  async function markRead(v) {
    const said = await ask('auto', v.id, { via: 'gisted' });
    if (!said.ok || !said.marked?.includes(v.id)) return;
    v.watched = true;
    v.eval.consumed_via = v.eval.consumed_via || 'gisted'; // the server keeps one it has
    repaint(true);
  }

  // -- the head of the page: who, when, the verdict (readerMeta and needHTML in wl.html) --
  const GRADES = ['S', 'A', 'B', 'C', 'D'];
  const AXES = [['enjoyment', 'Enjoy'], ['interest', 'Learn'], ['utility', 'Use']];
  const mustWatch = v => v.post?.watch_need === 'essential' || (v.user_mode || v.post?.mode || v.mode) === 'watch';
  const isRead = v => !!v.post?.grade;
  const isOwnVerdict = v => !!v.rating && (v.stage === 'post' || AXES.some(([a]) => v.eval[a] != null));
  const agentGrade = v => v.post?.grade || v.grade || null;
  const isRanked = v => v.overall != null;
  // Whose grade it is: ringed is yours, plain is Claude's after reading.
  function gradeBox(v) {
    const g = (v.rating && (isOwnVerdict(v) || !isRead(v)) ? v.rating : null) || agentGrade(v);
    if (!GRADES.includes(g)) return null;
    const own = isOwnVerdict(v), ag = agentGrade(v);
    const title = own ? 'Your grade' + (isRanked(v) ? ', from your ranking' : '') + (ag && ag !== g ? ', Claude said ' + ag : '')
      : "Claude's grade after reading" + (v.grade && v.grade !== g ? ', first guess ' + v.grade : '');
    return el('span', { className: 'gbox g-' + g + (own ? ' own' : ''), title }, g);
  }
  function fmtAge(date) {
    if (!date || date.length !== 8) return '';
    const up = Date.UTC(+date.slice(0, 4), +date.slice(4, 6) - 1, +date.slice(6, 8)), now = new Date();
    const days = Math.floor((Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()) - up) / 86400000);
    if (days <= 0) return 'today';
    if (days < 7) return days + 'd';
    if (days < 35) return Math.floor(days / 7) + 'w';
    if (days < 365) return Math.floor(days / 30) + 'mo';
    return Math.floor(days / 365) + 'y';
  }
  function ageWords(date) {
    const m = /^(\d+)(d|w|mo|y)$/.exec(fmtAge(date));
    return m ? m[1] + ' ' + { d: 'day', w: 'week', mo: 'month', y: 'year' }[m[2]] + (m[1] === '1' ? '' : 's') + ' ago' : fmtAge(date);
  }
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function moreAbout(v) { // only in the tooltip: none of it helps you choose
    const p = v.post || {}, d = v.upload_date, age = fmtAge(d);
    const when = d && d.length === 8 ? MONTHS[+d.slice(4, 6) - 1] + ' ' + d.slice(0, 4) + (age ? ' · ' + age + ' ago' : '') : '';
    const pace = v.wpm == null ? '' : Math.round(v.wpm) + ' words a minute, ' + (v.wpm > 145 ? 'dense talk' : v.wpm >= 90 ? 'balanced' : 'visual-heavy');
    return [when, pace, p.claude_score != null ? 'Claude scored it ' + p.claude_score : '', (p.purpose || []).join(', ')].filter(Boolean).join(' · ');
  }
  // One icon per tag. What the server sends is the inside of an svg as text: only plain shapes are made from it,
  // with their geometry and nothing else.
  const PLAIN_ICON = '<path d="M12.6 2.6A2 2 0 0 0 11.2 2H4a2 2 0 0 0-2 2v7.2a2 2 0 0 0 .6 1.4l8.7 8.7a2.4 2.4 0 0 0 3.4 0l6.6-6.6a2.4 2.4 0 0 0 0-3.4z"/><path d="M7.5 7.5h.01"/>';
  const GEOMETRY = ['d', 'cx', 'cy', 'r', 'rx', 'ry', 'x', 'y', 'x1', 'y1', 'x2', 'y2', 'width', 'height', 'points'];
  function tagIcon(markup) {
    const svg = svgEl('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' });
    for (const [, name, rest] of markup.matchAll(/<(path|circle|rect|line|polyline|polygon|ellipse)\b([^<>]*)>/g)) {
      const shape = svgEl(name, {});
      for (const [, key, value] of rest.matchAll(/([\w-]+)="([^"]*)"/g)) {
        if (GEOMETRY.includes(key) || key === 'fill' && /^(none|currentColor)$/.test(value)) shape.setAttribute(key, value);
      }
      svg.append(shape);
    }
    return svg;
  }
  function meta(v) {
    const words = [v.channel, ageWords(v.upload_date), v.sought_out === 'yes' && 'you went looking for this one'].filter(Boolean).join(' · ');
    const marks = (v.tags || []).map(t => attr(el('button', { type: 'button', className: 'tip' }, tagIcon(v.icons[t] || PLAIN_ICON),
      el('span', { className: 'pop' }, t)), { 'aria-label': 'Topic: ' + t }));
    return el('div', { className: 'readmeta' }, el('span', { title: moreAbout(v) }, words), marks.length > 0 && el('span', { className: 'marks' }, ...marks));
  }

  function tip(label, detail) {
    return detail ? el('button', { type: 'button', className: 'tip' }, label, el('span', { className: 'pop' }, detail)) : el('span', {}, label);
  }
  const LINK_ICON = 'M10 14a4 4 0 0 0 6 .4l3-3a4 4 0 0 0-5.700-5.700L12 7M14 10a4 4 0 0 0-6-.4l-3 3a4 4 0 0 0 5.700 5.700L12 17';
  function copy(link, label) {
    const pop = el('span', { className: 'pop', role: 'status' }, label);
    const b = attr(el('button', { type: 'button', className: 'tip copy', onclick: async () => {
      let said = 'Copied';
      try { await navigator.clipboard.writeText(link); } catch (e) { said = link; } // no clipboard: at least show it
      pop.textContent = said;
      if (said === 'Copied') setTimeout(() => { pop.textContent = label; }, 2000);
    } }, icon(LINK_ICON), pop), { 'aria-label': label });
    return b;
  }
  function sentence(s) {
    s = s.trim().charAt(0).toUpperCase() + s.trim().slice(1);
    return /[.!?]["”’)]?$/.test(s) ? s : s + '.';
  }
  const WAY_ICON = { read: ['M3 6h18M3 12h13M3 18h8'], watch: ['M7 4.5v15l12-7.5z', 'play'] };
  function verdict(v) {
    const p = v.post;
    if (!p || !p.watch_need) return null;
    const watch = mustWatch(v), both = !watch && p.watch_need === 'adds';
    const read = longPicked(v) ? v.long_min : p.read_min, seen = v.duration_s > 0 ? Math.max(1, Math.round(v.duration_s / 60)) : null, took = n => n ? ', ' + n + ' min' : '';
    // The reading page's link sits by the words about reading, YouTube's by those about watching.
    const page = v.publicHost ? copy('https://' + v.publicHost + '/watch?v=' + v.id, 'Copy the public link') : null;
    const tube = copy('https://youtu.be/' + v.id, 'Copy the YouTube link');
    const split = both && read && seen; // the headline names both, so it holds both
    const head = watch ? [el('span', {}, 'Watch it' + took(seen), tube)]
      : split ? [el('span', {}, 'Read ' + read + ' min', page || ','), ' ', el('span', {}, 'watch ' + seen + ' min', tube)]
      : [el('span', {}, both ? 'Read it, then watch' : 'Read it' + took(read), page)];
    const dots = (watch ? ['watch'] : both ? ['read', 'watch'] : ['read']).map(k => el('span', { className: 'wayicon' }, icon(...WAY_ICON[k])));
    const short = watch ? (p.watch_whole ? 'All of it' : p.watch_need === 'essential' ? 'Summary isn’t enough' : 'Better watched')
      : both ? 'Worth watching too' : 'No need to watch';
    const detail = [p.watch_why ? 'On screen: ' + sentence(p.watch_why) : '', p.verdict_note ? sentence(p.verdict_note) : ''].filter(Boolean).join(' ');
    const title = p.title_says ? tip('Title delivers', p.title_says)
      : p.title_delivers ? tip(p.title_delivers === 'no' ? 'Title doesn’t deliver' : 'Title only partly delivers', p.title_answer || '') : null;
    // The second line's link ends it, held to the last phrase so it never wraps alone.
    const phrase = tip(short, detail), last = el('span', { className: 'say' }, title || phrase, watch ? page : split ? null : tube);
    return el('div', { className: 'verdict' }, el('span', { className: 'wayicons' }, ...dots),
      el('div', {}, el('strong', {}, ...head), el('p', {}, ...(title ? [phrase, el('span', { className: 'sep', ariaHidden: 'true' }, '·')] : []), last)));
  }

  function meters(v) {
    return el('div', { className: 'meters' }, ...AXES.map(([field, word]) => {
      const said = v.post?.predicted_user?.[field] ?? null, r = v.ranks?.[field];
      const val = r ? Math.round(10 + (r.score - 800) / 10) / 10 : said; // its place, on the same 1 to 5
      if (val == null) return null;
      const segs = [1, 2, 3, 4, 5].map(n => el('i', { className: n <= val ? 'f' : n - 0.5 <= val ? 'h' : '' }));
      const who = r ? 'you ranked it ' + r.pos + ' of ' + r.of + (said != null ? ', Claude guessed ' + said : '') : "Claude's guess for you";
      return el('div', { className: 'meter', title: word + ' ' + val + ' of 5, ' + who },
        el('span', {}, ...(r ? [el('b', {}, word), ', yours'] : [word])),
        attr(el('div', { className: 'segs', role: 'img' }, ...segs), { 'aria-label': val + ' of 5, ' + who }));
    }));
  }

  function summary(v, raw) {
    const p = v.post || {}, parts = p.watch_whole || p.watch_need === 'unnecessary' ? [] : p.watch_parts || [];
    const text = el('div', { className: 'story' }), end = el('div', { className: 'eos' }), listen = el('div', { className: 'listen' });
    const lengths = v.long_min ? attr(el('div', { className: 'lengths', role: 'group' }), { 'aria-label': 'Which summary' }) : null;
    let turn = 0; // the last length picked wins
    async function fill() {
      const long = longPicked(v), mine = ++turn;
      lengths?.replaceChildren(...[[false, 'Short', p.read_min], [true, 'Long', v.long_min]].map(([is, word, n]) =>
        el('button', { type: 'button', ariaPressed: String(is === long), onclick: () => pick(is) }, word + (n ? ', ' + n + ' min' : ''))));
      stopChapters();
      stopReading();
      let md = body(raw);
      if (long) {
        text.replaceChildren(el('p', { className: 'dim' }, 'Loading the gist…'));
        const got = await ask('long', v.id);
        if (mine !== turn || !box.contains(text) || v.id !== video) return;
        if (!got.ok) { text.replaceChildren(el('p', {}, "Couldn't load the long one."), el('button', { type: 'button', className: 'linkbtn', onclick: fill }, 'Try again')); return; }
        md = got.text.trim() + (md.match(/\n\n\*\*(?:Worth watching yourself|One more thing)[^]*/) || [''])[0]; // the rest of the page stays
      }
      text.replaceChildren(...story(shortParagraphs(md), parts));
      setStory(text, v);
      if (long || p.long) setChapters(text, v.id);
      // "Watch it" and "Read it, then watch" wait for the watching: reading alone doesn't finish those.
      if (!mustWatch(v) && p.watch_need !== 'adds' && !v.watched && !v.dropped) whenRead([text], end, () => markRead(v));
    }
    function pick(long) {
      if (long === longPicked(v)) return;
      setPlace(v.id, -1 - (places[v.id] || 0));
      box.querySelector('.verdict')?.replaceWith(verdict(v));
      fill();
      showListen(v, listen);
    }
    show('Read summary',
      el('div', { className: 'top' }, hideButton(), gradeBox(v)),
      p.expect ? el('p', { className: 'lede' }, p.expect) : null, meta(v), verdict(v), lengths, listen, text, end,
      opinion(v.id), meters(v), form(v));
    fill();
    showListen(v, listen);
  }

  // -- Claude's take: written only at the button, then kept (wl.html has the same) -------
  function opinion(id) {
    const holder = el('div', { className: 'opinion' });
    async function look(write) {
      const got = await ask(write ? 'askOpinion' : 'opinion', id);
      if (write ? id !== video : !holder.isConnected || id !== video) return;
      const state = got.ok ? got.state : write ? 'failed' : 'away';
      const press = label => big(label, e => { e.target.disabled = true; look(true); });
      if (state === 'writing') holder.replaceChildren(line('Claude is checking it over. About half a minute.'));
      else if (state === 'done') {
        const links = got.sources.filter(u => /^https?:\/\//i.test(u)).flatMap((u, i) => [i ? ', ' : 'Sources: ',
          el('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, u.replace(/^https?:\/\/(www\.)?/i, '').split('/')[0])]);
        holder.replaceChildren(el('section', { className: 'said' }, el('h3', {}, 'Claude’s take'), ...got.take.split(/\n{2,}/).map(t => el('p', {}, t)),
          links.length > 0 && el('p', { className: 'sources' }, ...links)));
      } else if (state === 'failed') holder.replaceChildren(el('p', { className: 'status', role: 'status' }, got.message || 'That didn’t work.'), press('Try again'));
      else if (state === 'none') holder.replaceChildren(press('Claude’s take'));
      if (state === 'writing' || state === 'away') setTimeout(() => { if (holder.isConnected) look(); }, EVERY);
    }
    look();
    return holder;
  }

  // -- your review: the board's form (wl.html) without the note -------------------------
  // No grade or score here: a finished video is ranked against the others, on the board. Taps stay on the page and
  // go up together, at Finish or when the video or the tab is left. Only what was touched goes.
  const drafts = new Map(); // video -> { title, review, why }: not saved yet, and why not if it was tried
  let saves = Promise.resolve(), repaint = () => {};
  // One after the other, each taking the draft when its turn comes, so an older answer can't land last.
  function send(id) {
    return saves = saves.then(async () => {
      const d = drafts.get(id);
      if (!d) return;
      drafts.delete(id);
      const said = await ask('save', id, d);
      if (!said.ok) {
        const now = drafts.get(id) || {}; // tapped meanwhile: newer
        drafts.set(id, { title: d.title, why: said.message || 'Rundown said no.', review: { ...d.review, ...now.review } });
      }
      repaint();
      if (!run) rest();
    });
  }
  function sendAll() { [...drafts.keys()].forEach(send); }
  // Back on the tab: it may have been summarized meanwhile, from the board or the Watch Later sync.
  document.addEventListener('visibilitychange', () => { if (document.hidden) sendAll(); else if (!run) peek(); });

  function form(v) {
    const unsaved = drafts.get(v.id); // it failed to save before, and the summary was opened again
    if (unsaved) { Object.assign(v.eval, unsaved.review); v.watched = v.watched || !!unsaved.review.watched; }
    let via = v.eval.consumed_via || (v.watched ? null : 'gisted'), finishing = false, picked = false;
    const has = k => via === k || via === 'both';
    // How it was finished goes with everything: a review without it lands in the board's Backfill.
    function hold(review) {
      const d = drafts.get(v.id) || { title: v.title, review: {} }, sent = { ...(via && { consumed_via: via }), ...review };
      Object.assign(d.review, sent); Object.assign(v.eval, sent);
      drafts.set(v.id, d);
    }
    const marks = [];
    function field(label, options, pressed, tap) {
      return el('div', { className: 'field' }, el('span', {}, label), attr(el('div', { className: 'pick', role: 'group' }, ...options.map(([value, text]) => {
        const b = el('button', { type: 'button', onclick: e => {
          if (e.detail > 1) return; // a double click would take its own answer back
          tap(value, pressed(value));
          paint();
        } }, text);
        marks.push(() => { b.ariaPressed = String(pressed(value)); });
        return b;
      })), { 'aria-label': label }));
    }
    const head = el('strong'), said = el('span'), standing = el('div', { className: 'standing' });
    const says = el('p', { className: 'status', role: 'status' }), done = el('button', { type: 'button', className: 'big primary finish', onclick: finish });
    async function finish() {
      hold(v.watched ? {} : { watched: true }); // once: the server counts each one as another finish
      v.watched = finishing = true;
      paint();
      await send(v.id);
      finishing = false;
      paint();
    }
    // Not ranked yet: the board's ranking screen. Ranked: its places; "Rank again" is on the video's page there.
    function rankLine() {
      const to = hash => ({ href: v.board + '/wl#' + hash + v.id, target: '_blank', rel: 'noopener' });
      if (!isRanked(v)) return el('a', { className: 'big rank', ...to('rank=') }, 'Rank it');
      return el('p', { className: 'rankline' }, ...AXES.map(([a, word]) => el('span', {}, el('strong', {}, word), ' ' + v.ranks[a].pos + ' of ' + v.ranks[a].of)),
        el('a', { className: 'linkbtn', ...to('v=') }, 'Rank again'));
    }
    function paint(marked) {
      if (marked === true && picked) hold({ consumed_via: via }); // picked by hand, and Finish is no longer there to send it
      marks.forEach(m => m());
      const finished = v.watched && (finishing || !drafts.has(v.id));
      done.disabled = finished;
      done.textContent = finished ? '✓ Finished' : 'Finish';
      head.textContent = 'Your review' + (v.watched && isOwnVerdict(v) ? ': ' + v.rating : '');
      const guess = v.pre_rating || (v.rating && !isOwnVerdict(v) ? v.rating : null), ag = agentGrade(v);
      said.textContent = [ag && (isRead(v) ? 'Claude said ' + ag : 'Guessed ' + ag + ' from the title'), guess && 'you guessed ' + guess].filter(Boolean).join(', ');
      standing.replaceChildren(...(finished && !v.dropped ? [rankLine()] : []));
      const { why } = drafts.get(v.id) || {};
      says.textContent = why && !finishing ? 'Not saved: ' + why : '';
    }
    repaint = paint;
    const all = attr(el('section', { className: 'review form' },
      el('div', {}, el('div', { className: 'gradehead' }, head, said), standing),
      field('Was the gist enough?', [['gist-was-enough', 'The gist was enough'], ['watch-added', 'Watching added a bit'], ['watch-essential', 'You have to watch it']],
        x => v.eval.watch_need === x, (x, was) => hold({ watch_need: was ? null : x })),
      field('How did you finish it?', [['gisted', 'Read the gist'], ['watched', 'Watched it']], has, k => {
        const read = has('gisted') !== (k === 'gisted'), seen = has('watched') !== (k === 'watched');
        via = read && seen ? 'both' : read ? 'gisted' : seen ? 'watched' : null;
        picked = true;
        // By itself it is no review yet: it goes with the first answer or Finish.
        if (v.watched || drafts.has(v.id) || Object.values(v.eval).some(x => x != null)) hold({ consumed_via: via });
      }),
      el('div', { className: 'acts' }, done), says), { 'aria-label': 'Your review' });
    paint();
    return all;
  }

  // -- running it ---------------------------------------------------------------------
  let video = null; // the one this page is on
  let run = null;   // the button press being shown; a newer one, Hide or another video replaces it
  let known = null; // the server's word on this video: done, none, failed, fetching or writing
  let peeking;      // the next time to ask, while one is being written

  async function ask(what, id, body) {
    try { return await chrome.runtime.sendMessage({ ask: what, id, body }); }
    catch (e) { return { ok: false, message: 'The Rundown extension was updated. Reload this page.' }; }
  }
  function toPanel() { panel.host.scrollIntoView({ behavior: 'smooth' }); }
  // A press opens the summary, the next one shuts it. One that arrived after a wait hasn't been shown: that press goes to it.
  function press(e) {
    if (e.detail > 1) return; // a double click would open it and shut it again
    place();
    if (!run) { sendAll(); start(); }
    else if (run.unread) { run.unread = false; face('Hide summary', 'made'); toPanel(); }
    else hide();
  }

  async function start() {
    const mine = run = { id: video };
    loadFonts();
    if (known !== 'done') working(SAYS.none);
    else if (box.firstChild) working('Opening'); // Try again
    else face('Opening…', 'made'); // one already made just opens: no panel to wait in
    let next = 'run', first = true;
    for (;;) {
      const said = await ask(next, mine.id);
      if (run !== mine) return;
      const now = said.ok && next === 'state' ? said.jobs[0] : said;
      known = now.ok ? now.state : null;
      if (now.ok && now.state === 'done') break;
      // Once it is under way, a server that is away for a moment is asked again.
      if (now.ok ? now.state === 'failed' : next === 'run' || !['away', 'rate_limited'].includes(now.error)) { failed(now.message); return; }
      if (now.ok) working(SAYS[now.state]);
      else if (now.error === 'away') show('Waiting for Rundown…', bar([now.message + ' Still trying.']));
      next = now.state === 'none' ? 'run' : 'state'; // none: the server restarted and forgot it
      first = false;
      await new Promise(r => setTimeout(r, EVERY));
      if (run !== mine) return;
    }
    await saves; // a review just sent must be in what is read
    const got = await ask('read', mine.id);
    if (run !== mine) return;
    if (!got.ok) { failed(got.message || "The summary couldn't be read."); return; }
    summary({ ...got.video, board: got.base, icons: got.tag_icons || {}, publicHost: got.public_host || '' }, got.gist);
    mine.unread = !first;
    face(first ? 'Hide summary' : 'Read summary', 'made'); // only here: a summary is on the page
    if (first) toPanel(); // it was there already; after a wait, the page stays where you are
  }

  // YouTube changes video without loading a page, and redraws as it likes: look twice a second.
  function place() {
    const id = location.pathname === '/watch' ? new URLSearchParams(location.search).get('v') : null;
    if (id !== video) { video = id; known = null; hide(); }
    if (!id) return;
    const owner = document.querySelector('ytd-watch-metadata #top-row #owner');
    if (owner && pill.host.parentNode !== owner) owner.append(pill.host);
    if (!run || !box.firstChild) return;
    const comments = document.querySelector('#below ytd-comments#comments');
    if (comments ? comments.previousElementSibling !== panel.host : !panel.host.isConnected) {
      if (comments) comments.before(panel.host);
      else document.querySelector('ytd-watch-metadata')?.after(panel.host);
    }
  }
  place();
  setInterval(place, 500);
})();
