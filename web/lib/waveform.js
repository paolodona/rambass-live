// A picture of a recording that can be zoomed, played along with, and that carries things to drag:
// lyric lines, markers, parts of a song.
//
//   const wave = waveform({ ref, path, sha256, label: 'Backing track', overlays, onChange });
//   el.append(wave.el); wave.setMedia(player.media);
//
// Everything is in seconds on ONE clock that the caller picks. `offset` is where the first sample
// of the file sits on it (0 when the clock is the file's own). Bars stay the caller's business.
//
// Options
//   ref, path, sha256   the audio file, as in a piece's `outputs`
//   label               what it is, for a screen reader
//   offset = 0          see above
//   seconds             length of the clock, when it should be longer than the file
//   lines = []          fixed thin lines: [{ at, label, strong }] (bars). Labels show when they fit.
//   overlays = []       [{ id, start, end?, label, kind?, move?, min?, max?, tone? }]
//       no `end`        a marker (a line with a flag); otherwise a block
//       move            'all' (default: move it and drag its ends), 'body', 'ends', 'start', 'none'
//       min, max        how far it may go
//       tone            0..5, a shade; never the only difference, the label says what it is
//   minLength = 0.1     the shortest a block can get
//   snap(seconds, {id, edge}) -> seconds    where a dragged edge lands (a beat, a neighbour)
//   onInput(change)     while dragging:  { id, start, end, edge: 'start' | 'end' | 'body' }
//   onChange(change)    once, when let go or after a key. Keep it and call setOverlays.
//   onSelect(id)        a block was chosen (null: none)
//   onSeek(seconds)     a click on the picture. Without it the media element is moved.
//   describe(seconds)   how a position is said and shown (default 1:23.45)
// Returns
//   el, setMedia(audio | null), setOverlays(list), setLines(list), select(id, { focus, show }),
//   zoomTo(start, end), view() -> { start, end }, now() -> seconds, seek(seconds), destroy()
//
// Mouse: drag the picture to move along, ctrl + wheel zooms where the pointer is, alt or shift +
// wheel slides along, a click plays from there. Fingers: drag moves along, two fingers zoom. Keys on a block: left and right move it
// 10 ms (shift: 100 ms), up and down choose the one before and after. Its ends are sliders of
// their own. Keys on the picture: left and right one second, + and - zoom, 0 shows everything.
import { rawFetch, songPath, ApiError } from '../api.js';
import { h, fill } from './dom.js';
import { button, problem } from './ui.js';
import { wheelMove } from './wheel.js';

// ── sums, without a page ───────────────────────────────────────────────
export const MIN_SPAN = 0.5;
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

export function fitView(start, end, total) {
  const span = clamp(end - start, Math.min(MIN_SPAN, total), total);
  const from = clamp(start, 0, Math.max(0, total - span));
  return { start: from, end: from + span };
}
/** Zoom by `factor` (over 1 is closer) and keep the moment `at` where it is on the screen. */
export function zoomView(view, total, at, factor) {
  const span = clamp((view.end - view.start) / factor, Math.min(MIN_SPAN, total), total);
  const part = (at - view.start) / (view.end - view.start);
  return fitView(at - part * span, at - part * span + span, total);
}
export const xOf = (view, width, t) => ((t - view.start) / (view.end - view.start)) * width;
export const timeOf = (view, width, x) => view.start + (x / width) * (view.end - view.start);

/** What a block becomes when `edge` is moved to `to` seconds. */
export function dragged(item, edge, to, { minLength = 0.1, total = Infinity, snap = (s) => s } = {}) {
  const lo = Math.max(0, item.min ?? 0); const hi = Math.min(total, item.max ?? total);
  const round = (x) => Math.round(x * 1000) / 1000;
  if (item.end === undefined || item.end === null) return { start: round(clamp(snap(to), lo, hi)), end: item.end };
  if (edge === 'start') return { start: round(clamp(snap(to), lo, item.end - minLength)), end: item.end };
  if (edge === 'end') return { start: item.start, end: round(clamp(snap(to), item.start + minLength, hi)) };
  const length = item.end - item.start;
  const start = clamp(snap(to), lo, Math.max(lo, hi - length));
  return { start: round(start), end: round(start + length) };
}

/** Lowest and highest value for each of `width` columns, or null where the file has nothing. */
export function columns({ rate, values }, offset, view, width) {
  const count = values.length / 2; const out = [];
  const per = ((view.end - view.start) * rate) / width;
  const first = (view.start - offset) * rate;
  for (let x = 0; x < width; x += 1) {
    const from = Math.floor(first + x * per);
    const to = Math.max(from + 1, Math.floor(first + (x + 1) * per));
    if (to <= 0 || from >= count) { out.push(null); continue; }
    let low = 127; let high = -128;
    for (let i = Math.max(0, from); i < Math.min(count, to); i += 1) {
      if (values[2 * i] < low) low = values[2 * i];
      if (values[2 * i + 1] > high) high = values[2 * i + 1];
    }
    out.push([low, high]);
  }
  return out;
}

export function sayTime(s) {
  const hundredths = Math.round(Math.max(0, s) * 100);
  const rest = hundredths % 6000;
  return `${Math.floor(hundredths / 6000)}:${String(Math.floor(rest / 100)).padStart(2, '0')}.${String(rest % 100).padStart(2, '0')}`;
}

// ── the outline from the server ────────────────────────────────────────
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const kept = new Map();

/** `{rate, seconds, values: Int8Array}`; waits while the server is still making it. */
export async function loadPeaks(ref, path, sha256, { alive = () => true, delay = 2000 } = {}) {
  const url = `${songPath(ref)}/peaks?path=${encodeURIComponent(path)}${sha256 ? `&v=${encodeURIComponent(sha256)}` : ''}`;
  if (sha256 && kept.has(url)) return kept.get(url);
  for (let i = 0; i < 90 && alive(); i += 1) {
    const res = await rawFetch(url);
    let body = null;
    try { body = await res.json(); } catch { /* not ours */ }
    if (res.status === 200 && body) {
      const raw = atob(body.peaks);
      const values = new Int8Array(raw.length);
      for (let n = 0; n < raw.length; n += 1) values[n] = raw.charCodeAt(n);
      const peaks = { rate: body.rate, seconds: body.seconds, values };
      if (sha256) { kept.set(url, peaks); if (kept.size > 6) kept.delete(kept.keys().next().value); }
      return peaks;
    }
    if (res.status !== 202) throw new ApiError(res.status, body);
    await wait(delay);
  }
  if (!alive()) return null;
  throw new ApiError(504, null, 'The picture of this recording takes very long. Come back in a few minutes.');
}

// ── the picture ────────────────────────────────────────────────────────
export function waveform({ ref, path, sha256, label = 'Recording', offset = 0, seconds = 0, lines = [], overlays = [],
  minLength = 0.1, snap = (s) => s, onInput, onChange, onSelect, onSeek, describe = sayTime }) {
  let peaks = null; let total = Math.max(seconds, 1); let view = { start: 0, end: total };
  let items = []; let marks = lines; let chosen = null; let media = null; let frame = 0; let gone = false;
  let drag = null; let touched = false; let playAt = 0;
  const nodes = new Map(); const pointers = new Map(); let pinch = null; let pan = null;

  const canvas = h('canvas', { 'aria-hidden': 'true' });
  const head = h('div', { class: 'wave-head', 'aria-hidden': 'true' });
  const layer = h('div', { class: 'wave-layer', role: 'group', 'aria-label': `Things on the ${label.toLowerCase()}` });
  const pad = h('div', { class: 'wave-pad', tabindex: 0, role: 'slider', 'aria-label': `Position in ${label}`,
    'aria-valuemin': 0, 'aria-valuemax': 0, 'aria-valuenow': 0 });
  const stage = h('div', { class: 'wave-stage' }, canvas, pad, layer, head);
  const status = h('p', { class: 'quiet wave-note', role: 'status' }, 'Drawing the recording.');
  const zoomBtn = (text, says, fn) => button(text, { class: 'small', 'aria-label': says, onclick: fn });
  const tools = h('div', { class: 'wave-tools' },
    zoomBtn('−', 'Zoom out', () => zoom(0.5)), zoomBtn('+', 'Zoom in', () => zoom(2)),
    zoomBtn('Whole song', 'Show the whole song', () => setView(0, total)),
    zoomBtn('‹', 'Earlier', () => shift(-0.5)), zoomBtn('›', 'Later', () => shift(0.5)));
  const el = h('div', { class: 'wave' }, stage, tools, status);

  const width = () => stage.clientWidth || 1;
  const now = () => playAt;
  const span = () => view.end - view.start;

  function setView(start, end) { view = fitView(start, end, total); touched = true; draw(); }
  function zoom(factor, at) {
    const here = playAt >= view.start && playAt <= view.end ? playAt : (view.start + view.end) / 2;
    view = zoomView(view, total, at ?? here, factor); touched = true; draw();
  }
  function shift(part) { setView(view.start + part * span(), view.end + part * span()); }
  function show(start, end = start) {
    if (start >= view.start && end <= view.end) return;
    const length = Math.max(span(), (end - start) * 1.2);
    setView(start - length * 0.2, start + length * 0.8);
  }

  let queued = 0;
  function draw() { if (!queued && !gone) queued = requestAnimationFrame(() => { queued = 0; paint(); }); }
  function paint() {
    const w = width(); const tall = stage.clientHeight; const dpr = globalThis.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(tall * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(tall * dpr);
    }
    const pen = canvas.getContext('2d'); const look = getComputedStyle(el);
    pen.setTransform(dpr, 0, 0, dpr, 0, 0);
    pen.clearRect(0, 0, w, tall);
    drawLines(pen, look, w, tall);
    if (peaks) {
      pen.fillStyle = look.getPropertyValue('--wave');
      const mid = tall / 2; const scale = (tall / 2 - 4) / loudest;
      columns(peaks, offset, view, Math.round(w)).forEach((c, x) => {
        if (c) pen.fillRect(x, mid - c[1] * scale, 1, Math.max(1, (c[1] - c[0]) * scale));
      });
    }
    placeItems(w); placeHead();
  }
  function drawLines(pen, look, w, tall) {
    let room = -Infinity;
    pen.font = `600 12px ${look.fontFamily}`;
    // Lines closer than a finger's width would be a grey wall.
    const near = marks.filter((m) => m.at >= view.start && m.at <= view.end);
    const thin = near.length > w / 6;
    for (const m of near) {
      if (thin && !m.strong) continue;
      const x = Math.round(xOf(view, w, m.at)) + 0.5;
      pen.fillStyle = look.getPropertyValue(m.strong ? '--edge' : '--line');
      pen.fillRect(x, 0, 1, tall);
      if (m.label && x > room) {
        pen.fillStyle = look.getPropertyValue('--soft');
        pen.fillText(m.label, x + 3, tall - 5);
        room = x + pen.measureText(m.label).width + 14;
      }
    }
  }
  let loudest = 127;

  // things on it --------------------------------------------------------
  const isBlock = (item) => item.end !== undefined && item.end !== null;
  const may = (item, edge) => {
    const move = item.move || 'all';
    if (!isBlock(item)) return edge === 'body' && move !== 'none';
    return move === 'all' || move === edge || (move === 'ends' && edge !== 'body');
  };
  const words = (item) => `${item.label}, ${describe(item.start)}${isBlock(item) ? ` to ${describe(item.end)}` : ''}`;

  function makeNode(item) {
    const text = h('span', { class: 'wave-label' });
    const body = h('button', { type: 'button', class: 'wave-body', 'data-focus': `wave-${item.id}` }, text);
    const ends = {};
    const node = h('div', { class: 'wave-item' }, body);
    if (isBlock(item)) {
      for (const edge of ['start', 'end']) {
        ends[edge] = h('div', { class: `wave-end ${edge}`, role: 'slider', tabindex: -1, 'aria-valuemin': 0 });
        node.append(ends[edge]);
      }
    }
    for (const [edge, part] of [['body', body], ...Object.entries(ends)]) {
      part.addEventListener('pointerdown', (e) => grab(e, item.id, edge));
      part.addEventListener('keydown', (e) => keys(e, item.id, edge));
      part.addEventListener('focus', () => { if (chosen !== item.id) choose(item.id, true); });
    }
    return { node, body, text, ends };
  }
  function placeItems(w = width()) {
    for (const item of items) {
      const n = nodes.get(item.id);
      const on = item.id === chosen;
      const x = xOf(view, w, item.start); const x2 = isBlock(item) ? xOf(view, w, item.end) : x;
      const seen = x2 >= -40 && x <= w + 40;
      n.node.hidden = !seen && !on;
      if (n.node.hidden) continue;
      n.node.className = `wave-item ${isBlock(item) ? 'block' : 'flag'} tone${item.tone ?? 0}${on ? ' on' : ''}${may(item, 'body') ? '' : ' still'}`;
      n.node.style.transform = `translateX(${x}px)`;
      n.node.style.width = isBlock(item) ? `${Math.max(3, x2 - x)}px` : '';
      // A long block keeps its name in sight while its start is off the screen.
      n.text.style.marginLeft = x < 0 && isBlock(item) ? `${Math.min(-x, x2 - x - 20)}px` : '';
      n.text.textContent = item.label;
      n.body.setAttribute('aria-label', words(item));
      n.body.setAttribute('aria-pressed', on ? 'true' : 'false');
      n.body.setAttribute('title', words(item));
      n.body.setAttribute('tabindex', on || (chosen === null && item === items[0]) ? 0 : -1);
      for (const [edge, part] of Object.entries(n.ends)) {
        part.hidden = !may(item, edge);
        part.setAttribute('tabindex', on ? 0 : -1);
        part.setAttribute('aria-label', `${edge === 'start' ? 'Start' : 'End'} of ${item.label}`);
        part.setAttribute('aria-valuemax', total.toFixed(2));
        part.setAttribute('aria-valuenow', item[edge].toFixed(2));
        part.setAttribute('aria-valuetext', describe(item[edge]));
      }
    }
  }
  function setOverlays(next) {
    items = next.map((item) => ({ ...item })).sort((a, b) => a.start - b.start);
    if (drag) { // what is under the finger stays there
      const at = items.findIndex((i) => i.id === drag.id);
      if (at < 0) drag = null; else Object.assign(items[at], { start: drag.item.start, end: drag.item.end });
      if (drag) drag.item = items[at];
    }
    const ids = new Set(items.map((i) => i.id));
    for (const [id, n] of nodes) if (!ids.has(id)) { n.node.remove(); nodes.delete(id); }
    for (const item of items) {
      const had = nodes.get(item.id);
      if (had && Boolean(had.ends.start) !== isBlock(item)) { had.node.remove(); nodes.delete(item.id); }
      if (!nodes.has(item.id)) { nodes.set(item.id, makeNode(item)); }
    }
    // Reading order is time order, and moving a node would take the keyboard away from it.
    items.forEach((item, i) => {
      const { node } = nodes.get(item.id);
      if (layer.children[i] === node) return;
      const held = node.contains(document.activeElement) ? document.activeElement : null;
      layer.insertBefore(node, layer.children[i] || null);
      if (held) held.focus({ preventScroll: true });
    });
    if (chosen !== null && !ids.has(chosen)) chosen = null;
    draw();
  }
  function choose(id, tell) {
    const same = chosen === id;
    chosen = id;
    placeItems();
    if (tell && !same) onSelect?.(id);
  }
  function select(id, { focus = false, show: reveal = true } = {}) {
    choose(id, false);
    const item = items.find((i) => i.id === id);
    if (!item) return;
    if (reveal) show(item.start, isBlock(item) ? item.end : item.start);
    if (focus) { placeItems(); nodes.get(id).body.focus({ preventScroll: true }); }
  }

  function move(item, edge, to) {
    const next = dragged(item, edge, to, { minLength, total, snap: (s) => snap(s, { id: item.id, edge }) });
    if (next.start === item.start && next.end === item.end) return false;
    Object.assign(item, next);
    placeItems();
    return true;
  }
  const change = (item, edge) => ({ id: item.id, start: item.start, end: item.end, edge });

  function grab(e, id, edge) {
    if (e.button || pointers.size) return;
    const item = items.find((i) => i.id === id);
    e.stopPropagation();
    choose(id, true);
    if (!may(item, edge)) return;
    const from = edge === 'end' ? item.end : item.start;
    drag = { id, item, edge, from, x: e.clientX, was: { start: item.start, end: item.end }, moved: false };
    const target = e.currentTarget;
    target.setPointerCapture(e.pointerId);
    const go = (ev) => {
      if (!drag || ev.pointerId !== e.pointerId) return;
      if (!drag.moved && Math.abs(ev.clientX - drag.x) < 4) return;
      drag.moved = true;
      if (move(drag.item, edge, drag.from + ((ev.clientX - drag.x) / width()) * span())) onInput?.(change(drag.item, edge));
    };
    const end = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      target.removeEventListener('pointermove', go);
      target.removeEventListener('pointerup', end);
      target.removeEventListener('pointercancel', end);
      const d = drag; drag = null;
      if (!d || !d.moved) return;
      if (ev.type === 'pointercancel') { Object.assign(d.item, d.was); placeItems(); onInput?.(change(d.item, edge)); return; }
      if (d.item.start !== d.was.start || d.item.end !== d.was.end) onChange?.(change(d.item, edge));
    };
    target.addEventListener('pointermove', go);
    target.addEventListener('pointerup', end);
    target.addEventListener('pointercancel', end);
  }
  function keys(e, id, edge) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const at = items.findIndex((i) => i.id === id); const item = items[at];
    if (edge === 'body' && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      e.preventDefault();
      const next = items[at + (e.key === 'ArrowDown' ? 1 : -1)];
      if (next) { select(next.id, { focus: true }); onSelect?.(next.id); }
      return;
    }
    const side = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1 }[e.key];
    if (!side) return;
    e.preventDefault();
    if (!may(item, edge)) return;
    const step = side * (e.shiftKey ? 0.1 : 0.01);
    const from = edge === 'end' ? item.end : item.start;
    // With snapping, a small step would fall back to where it was: go on until it lands elsewhere.
    for (let n = 1; n <= 400; n += 1) if (move(item, edge, from + step * n)) { onChange?.(change(item, edge)); break; }
    show(edge === 'end' ? item.end : item.start);
  }

  // moving along, zooming, playing --------------------------------------
  function seek(t) {
    playAt = clamp(t, 0, total);
    if (onSeek) onSeek(playAt);
    else if (media) media.currentTime = Math.max(0, playAt - offset);
    placeHead();
  }
  function placeHead() {
    const x = xOf(view, width(), playAt);
    head.hidden = x < -1 || x > width() + 1;
    head.style.transform = `translateX(${x}px)`;
    pad.setAttribute('aria-valuemax', total.toFixed(1));
    pad.setAttribute('aria-valuenow', playAt.toFixed(1));
    pad.setAttribute('aria-valuetext', describe(playAt));
  }
  const here = (x) => timeOf(view, width(), x - stage.getBoundingClientRect().left);
  pad.addEventListener('pointerdown', (e) => {
    if (e.button) return;
    pad.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, e.clientX);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { gap: Math.max(20, Math.abs(a - b)), at: here((a + b) / 2), view }; pan = null;
    } else if (pointers.size === 1) pan = { x: e.clientX, view, moved: false };
  });
  pad.addEventListener('pointermove', (e) => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, e.clientX);
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      view = zoomView(pinch.view, total, pinch.at, Math.max(20, Math.abs(a - b)) / pinch.gap); touched = true; draw();
    } else if (pan) {
      const dx = e.clientX - pan.x;
      if (Math.abs(dx) > 5) pan.moved = true;
      if (pan.moved) {
        const by = (-dx / width()) * (pan.view.end - pan.view.start);
        view = fitView(pan.view.start + by, pan.view.end + by, total); touched = true; draw();
      }
    }
  });
  const lift = (e) => {
    if (!pointers.delete(e.pointerId)) return;
    if (pan && !pan.moved && e.type === 'pointerup') seek(here(e.clientX));
    pan = null; if (pointers.size < 2) pinch = null;
  };
  pad.addEventListener('pointerup', lift);
  pad.addEventListener('pointercancel', lift);
  stage.addEventListener('wheel', (e) => {
    const turn = wheelMove(e, width());
    if (turn?.zoom) { e.preventDefault(); zoom(turn.zoom, here(e.clientX)); } else if (turn) { e.preventDefault(); shift(turn.slide / width()); } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      e.preventDefault(); shift(e.deltaX / width());
    }
  }, { passive: false });
  pad.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const doing = { ArrowLeft: () => seek(playAt - (e.shiftKey ? 0.1 : 1)), ArrowRight: () => seek(playAt + (e.shiftKey ? 0.1 : 1)),
      Home: () => seek(0), End: () => seek(total), '+': () => zoom(2), '=': () => zoom(2), '-': () => zoom(0.5), 0: () => setView(0, total) }[e.key];
    if (!doing) return;
    e.preventDefault(); doing(); show(playAt);
  });

  const tick = () => {
    frame = 0;
    if (gone || !media) return;
    if (!el.isConnected) return;
    playAt = media.currentTime + offset;
    if (!media.paused) {
      // Follow it, except while somebody is dragging something.
      if ((playAt > view.end || playAt < view.start) && !drag && !pan && !pinch) { view = fitView(playAt, playAt + span(), total); draw(); }
      frame = requestAnimationFrame(tick);
    }
    placeHead();
  };
  const follow = () => { if (!frame) frame = requestAnimationFrame(tick); };
  const EVENTS = ['play', 'pause', 'seeked', 'timeupdate', 'loadedmetadata'];
  function setMedia(next) {
    for (const name of EVENTS) media?.removeEventListener(name, follow);
    media = next;
    for (const name of EVENTS) media?.addEventListener(name, follow);
    if (media) follow();
  }

  const sizes = globalThis.ResizeObserver ? new ResizeObserver(draw) : null;
  sizes?.observe(stage);
  let begun = false;
  const alive = () => { if (el.isConnected) begun = true; return !gone && (el.isConnected || !begun); };
  async function load() {
    try {
      peaks = await loadPeaks(ref, path, sha256, { alive });
      if (gone || !peaks) return;
      loudest = Math.max(4, ...columns(peaks, 0, { start: 0, end: peaks.seconds }, 400).map((c) => (c ? Math.max(-c[0], c[1]) : 0)));
      total = Math.max(seconds, offset + peaks.seconds);
      view = touched ? fitView(view.start, view.end, total) : { start: 0, end: total };
      status.textContent = ''; draw();
    } catch (err) {
      if (!gone) fill(status, problem(err), button('Try again', { class: 'small', onclick: () => { status.textContent = 'Drawing the recording.'; load(); } }));
    }
  }
  setOverlays(overlays);
  load();
  return {
    el, setMedia, setOverlays, select, seek, now,
    setLines: (next) => { marks = next; draw(); },
    zoomTo: setView, view: () => ({ ...view }),
    destroy() { gone = true; setMedia(null); sizes?.disconnect(); cancelAnimationFrame(frame); cancelAnimationFrame(queued); },
  };
}
