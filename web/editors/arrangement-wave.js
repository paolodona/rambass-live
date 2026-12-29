// The picture of a recording: loudness, bars, sections as flags that can be dragged, and the
// marker. It scrolls like any other box; only what is in view is drawn.
import { h, fill } from '../lib/dom.js';
import { rulerBar } from '../lib/clock.js';
import { wheelMove } from '../lib/wheel.js';
import { PEAK_RATE } from './arrangement-audio.js';
import { toBar, sayPosition } from './arrangement-rules.js';

const HEIGHT = 148;
const FLAGS = 60;                 // two rows of flags above the sound
const CLOSEST = 400;              // pixels a second

/** `on`: {seek(seconds), move(row, {bar, beat}), pick(row)}. `view()` says what to draw:
 *  {sound, seconds, now, grid, facts, rows, lastBar, picked}. */
export function wave(view, on, onZoom = () => {}) {
  const canvas = h('canvas', { height: HEIGHT, class: 'ear-canvas', tabindex: 0, role: 'slider', 'aria-label': 'Marker in the song', 'data-focus': 'ear-marker' });
  const marker = h('div', { class: 'ear-now', 'aria-hidden': 'true' });
  const flags = h('div', {});
  const inner = h('div', { class: 'ear-inner' }, canvas, flags, marker);
  const el = h('div', { class: 'ear-wave' }, inner);
  let scale = 0; let frame = 0; let handsOff = 0; let ours = 0;
  const colour = {};

  const wide = () => el.clientWidth || 300;
  const fit = () => wide() / Math.max(1, view().seconds);
  const px = () => Math.max(fit(), scale);

  function draw() {
    frame = 0;
    if (!el.isConnected) return;
    const v = view(); const w = wide(); const left = el.scrollLeft; const p = px(); const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = HEIGHT * dpr; canvas.style.width = `${w}px`; canvas.style.height = `${HEIGHT}px`; }
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, HEIGHT);
    const mid = FLAGS + (HEIGHT - FLAGS - 14) / 2; const tall = (HEIGHT - FLAGS - 18) / 2;
    const x = (t) => t * p - left;
    if (v.grid) {                                     // outside the band's part
      g.fillStyle = colour.out;
      const from = x(v.grid.timeAt(0)); if (from > 0) g.fillRect(0, FLAGS, from, HEIGHT - FLAGS);
      if (v.lastBar) { const end = x(v.grid.timeAt(v.lastBar * v.grid.num)); if (end < w) g.fillRect(Math.max(0, end), FLAGS, w, HEIGHT - FLAGS); }
    }
    if (v.sound) {
      g.fillStyle = colour.sound;
      const { peaks } = v.sound;
      for (let i = 0; i < w; i += 1) {
        const a = Math.floor(((i + left) / p) * PEAK_RATE); const b = Math.max(a + 1, Math.floor(((i + 1 + left) / p) * PEAK_RATE));
        let most = 0; for (let n = a; n < b && n < peaks.length; n += 1) if (peaks[n] > most) most = peaks[n];
        const r = Math.max(0.5, most * tall); g.fillRect(i, mid - r, 1, r * 2);
      }
    }
    if (v.grid) {
      const { num, step } = v.grid; const beatWide = step * p; const barWide = beatWide * num;
      const every = [1, 2, 4, 8, 16, 32, 64].find((n) => n * barWide >= 44) || 128;
      const first = Math.floor(v.grid.beatAt(left / p)); const last = Math.ceil(v.grid.beatAt((left + w) / p));
      g.font = '600 11px Archivo, system-ui, sans-serif'; g.textBaseline = 'bottom';
      for (let k = first; k <= last; k += 1) {
        const bar = Math.floor(k / num) + 1; const down = k - (bar - 1) * num === 0; const at = Math.round(x(v.grid.timeAt(k)));
        const ruler = rulerBar(bar, v.facts);
        if (ruler < 1 && !down) continue;
        const named = down && (((bar - 1) % every) + every) % every === 0 && ruler >= 1;
        if (!named && !(down && barWide >= 9) && !(beatWide >= 14)) continue;
        g.fillStyle = named ? colour.ink : down ? colour.edge : colour.line;
        g.fillRect(at, named ? FLAGS : down ? FLAGS + 4 : FLAGS + 16, 1, HEIGHT - FLAGS - (named ? 0 : down ? 14 : 26));
        if (named) g.fillText(String(ruler), at + 3, HEIGHT - 1);
      }
    }
    place();
  }
  function place() {
    const v = view();
    marker.style.transform = `translateX(${v.now * px()}px)`;
    if (v.grid) {
      canvas.setAttribute('aria-valuemin', 0); canvas.setAttribute('aria-valuemax', Math.round(v.seconds)); canvas.setAttribute('aria-valuenow', Math.round(v.now));
      const k = Math.round(v.grid.beatAt(v.now)); const at = toBar(k, v.grid.num);
      canvas.setAttribute('aria-valuetext', rulerBar(at.bar, v.facts) < 1 ? 'before the song' : `Reaper ${sayPosition(at, v.facts)}`);
    }
  }
  const later = () => { if (!frame) frame = requestAnimationFrame(draw); };

  function drawFlags() {
    const v = view(); const p = px();
    const active = document.activeElement && flags.contains(document.activeElement) ? document.activeElement.getAttribute('data-row') : null;
    const xs = v.grid ? v.rows.map((r) => v.grid.timeAt((r.bar - 1) * v.grid.num + r.beat - 1) * p) : [];
    const crowded = xs.some((x, i) => i && x - xs[i - 1] < Math.max(48, v.rows[i - 1].name.length * 8 + 20));
    fill(flags, v.grid && v.rows.map((row, i) => {
      const x = xs[i]; const lane = crowded ? i % 2 : 0; const next = xs[i + (crowded ? 2 : 1)] ?? x + 200;
      const size = Math.max(24, Math.min(180, next - x - 2));
      const flag = h('button', { type: 'button', class: `ear-flag${v.picked === row.id ? ' on' : ''}`, 'data-row': row.id, title: row.name,
        'aria-label': `${row.name || 'No name'}, ${sayPosition(row, v.facts)}. The arrow keys move it one beat, with Shift one bar.` }, row.name || '?');
      flag.style.left = `${x}px`; flag.style.top = `${lane * 29 + 1}px`; flag.style.maxWidth = `${size}px`;
      drag(flag, row);
      return flag;
    }));
    if (active) [...flags.children].find((f) => f.getAttribute('data-row') === active)?.focus({ preventScroll: true });
  }

  function drag(flag, row) {
    let from = null; let to = null;
    const where = (event) => {
      const v = view(); const t = (event.clientX - inner.getBoundingClientRect().left - from.grab) / px();
      return Math.max(0, Math.round(v.grid.beatAt(t)));
    };
    flag.addEventListener('pointerdown', (event) => {
      if (event.button) return;
      from = { x: event.clientX, grab: event.clientX - flag.getBoundingClientRect().left }; to = null;
      flag.setPointerCapture(event.pointerId);
    });
    flag.addEventListener('pointermove', (event) => {
      if (!from || (to === null && Math.abs(event.clientX - from.x) < 6)) return;
      const v = view(); to = where(event);
      flag.style.left = `${v.grid.timeAt(to) * px()}px`; flag.classList.add('moving');
      flag.textContent = sayPosition(toBar(to, v.grid.num), v.facts);
    });
    flag.addEventListener('pointerup', () => {
      const landed = to; from = null; to = null;
      if (landed === null) return;
      flag.dataset.moved = 'yes';                       // the click that follows is not a press
      on.move(row, toBar(landed, view().grid.num));
    });
    flag.addEventListener('pointercancel', () => { from = null; to = null; drawFlags(); });
    flag.addEventListener('click', () => { if (!flag.dataset.moved) on.pick(row); });
    flag.addEventListener('keydown', (event) => {
      const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (!by) return;
      event.preventDefault();
      const { num } = view().grid; const k = (row.bar - 1) * num + row.beat - 1 + by * (event.shiftKey ? num : 1);
      if (k >= 0) on.move(row, toBar(k, num));
    });
  }

  function show(seconds, part = 0.5) {
    const at = seconds * px() - wide() * part;
    ours = Date.now(); el.scrollLeft = at; later();
  }
  function size() { inner.style.width = `${Math.max(wide(), Math.floor(view().seconds * px()))}px`; drawFlags(); later(); }

  el.addEventListener('scroll', () => { if (Date.now() - ours > 150) handsOff = Date.now() + 3000; later(); }, { passive: true });
  // Ctrl and the wheel zoom about the pointer, alt and the wheel slide along. Either is somebody
  // looking, so the marker does not pull the picture back at once.
  el.addEventListener('wheel', (event) => {
    const turn = wheelMove(event, wide());
    if (!turn) return;
    event.preventDefault(); handsOff = Date.now() + 3000;
    if (turn.slide !== undefined) { el.scrollLeft += turn.slide; later(); return; }
    const x = event.clientX - el.getBoundingClientRect().left; const at = (el.scrollLeft + x) / px();
    closer(turn.zoom); ours = Date.now(); el.scrollLeft = at * px() - x; onZoom();
  }, { passive: false });
  function closer(times) {
    const next = Math.min(CLOSEST, px() * times);
    scale = next <= fit() * 1.05 ? 0 : next; size();
  }
  canvas.addEventListener('click', (event) => on.seek((event.clientX - inner.getBoundingClientRect().left) / px()));
  canvas.addEventListener('keydown', (event) => {
    const v = view(); const n = v.grid.num;
    const by = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1, PageDown: -n, PageUp: n }[event.key];
    let t = null;
    if (by) t = v.grid.timeAt(Math.round(v.grid.beatAt(v.now)) + by * (event.shiftKey && Math.abs(by) === 1 ? n : 1));
    else if (event.key === 'Home') t = Math.max(0, v.grid.timeAt(0));
    else if (event.key === 'End') t = v.lastBar ? v.grid.timeAt((v.lastBar - 1) * n) : v.seconds;
    if (t === null) return;
    event.preventDefault(); on.seek(t); keep();
  });
  /** The marker stays in view while the song plays, unless somebody is looking elsewhere. */
  function keep() {
    const x = view().now * px() - el.scrollLeft; const w = wide();
    if (x < 0 || x > w * 0.9) show(view().now, 0.15);
  }
  if (globalThis.ResizeObserver) new ResizeObserver(() => { if (el.isConnected) size(); }).observe(el);

  return {
    el,
    refresh() {
      if (!colour.ink) {
        const css = getComputedStyle(document.documentElement); const of = (n) => css.getPropertyValue(n).trim();
        Object.assign(colour, { ink: of('--ink'), edge: of('--edge'), line: of('--line'), sound: '#8f9fe8', out: 'rgb(8 5 28 / .55)' });
      }
      size();
    },
    follow() { place(); if (Date.now() > handsOff) keep(); },
    moved() { place(); keep(); },
    zoom(times) { closer(times); show(view().now); },
    /** At least this close, with the marker in the middle. */
    near(perSecond) { if (px() < perSecond) scale = perSecond; size(); show(view().now); },
    closest: () => px() >= CLOSEST - 1, whole: () => px() <= fit() * 1.05,
  };
}
