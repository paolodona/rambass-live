// The grid of one section: a row for each drum, a place for each step, loud hits tall. Drawn as
// plain boxes with one real button on top, the cursor, so a long section stays light and the
// keyboard and a screen reader have one thing to follow, not two thousand.
import { h, fill } from '../lib/dom.js';
import { drumName } from '../lib/kit.js';
import { wheelMove } from '../lib/wheel.js';
import { cells, dueAt, loopSpan, sayBeat } from './drums-model.js';

export const ZOOMS = [12, 17, 24, 32, 44, 60];
/** Steps to a beat that can be chosen, and what they are called. */
export const GRIDS = [[1, 'Quarters'], [2, '8ths'], [3, '8th triplets'], [4, '16ths'], [6, '16th triplets'], [8, '32nds']];
/** A step, in pixels, when a beat is `wide`: never too narrow to press. */
export const cellWidth = (wide, subdivision) => Math.max(14, wide / subdivision);
const NEAR = 0.6;   // of a step: as far as a finger may miss a hit
export const loudness = (v) => (v < 40 ? 'very soft' : v < 76 ? 'soft' : v < 105 ? 'normal' : v < 123 ? 'loud' : 'very loud');

export const WAVE_HIGH = 112;
/** How much of the row a peak fills, 0 to 1. The loudest of the section fills it, and the quiet
 *  ones are lifted: drawn to scale, a hi-hat beside a kick is a flat line. */
export const barOf = (amp, top) => (Math.min(1, Math.max(0, amp) / (top || 1))) ** 0.55;

/** `[top, height]` of one column of the picture, around the middle line of a row `high` tall. */
export function waveBar(lo, hi, top, high) {
  const half = (high / 2) * 0.96; const up = barOf(hi, top) * half; const down = barOf(-lo, top) * half;
  return [high / 2 - up, Math.max(1, up + down)];
}

export function drumGrid({ look, onAdd, onPick, onKey, onHear, onSeek = () => {}, onMove = () => {}, onLoop = () => {} }) {
  const rows = h('div', { class: 'dg-rows' });
  const marks = h('div', { class: 'dg-marks', 'aria-hidden': 'true' });
  const ruler = h('div', { class: 'dg-ruler', 'aria-hidden': 'true' });
  const canvas = h('canvas', { class: 'dg-canvas', 'aria-hidden': 'true' });
  const waveName = h('span', { class: 'dg-name' }, 'Original');
  const waveRow = h('div', { class: 'dg-wave', 'aria-hidden': 'true' }, waveName, h('div', { class: 'dg-view' }, canvas));
  const head = h('div', { class: 'dg-head', 'aria-hidden': 'true' });
  const band = h('div', { class: 'dg-loop', 'aria-hidden': 'true' });
  const cursor = h('button', { type: 'button', class: 'dg-cursor', 'data-focus': 'grid', 'aria-describedby': 'dg-help' });
  const inner = h('div', { class: 'dg-inner' }, marks, h('div', { class: 'dg-top' }, h('span', { class: 'dg-name' }), ruler), waveRow, rows, band, cursor, head);
  const scroller = h('div', { class: 'dg', role: 'group', 'aria-label': 'Drum grid' }, inner);
  const live = h('p', { class: 'sr', role: 'status' });
  const more = h('div', { class: 'dg-all' });
  const el = h('div', { class: 'dg-box' }, scroller, more, live,
    h('p', { class: 'sr', id: 'dg-help' }, 'Arrow keys move over the grid. Enter adds a hit or chooses the one that is there. Delete takes it out. Drag a hit, or hold Shift with an arrow, to move it in time or to another drum. Plus and minus make it louder or softer.'));
  let v = null; let all = []; let zoom = null; let wide = null; let at = { row: 0, cell: 0 }; let touched = 0;
  const names = new Map();

  const nameWidth = () => names.values().next().value?.offsetWidth || 104;
  const total = () => all.length * zoom;
  const xOf = (sec) => (sec / v.section.duration) * total();
  const cellAt = (sec) => { let best = 0; for (let i = 0; i < all.length; i += 1) if (Math.abs(all[i].at - sec) < Math.abs(all[best].at - sec)) best = i; return best; };
  const step = () => v.section.duration / Math.max(1, all.length);

  function fit() {
    const width = (scroller.clientWidth || 360) - 104;
    if (width < 600) return ZOOMS[3];
    const want = width / Math.min(all.length, 4 * (v.section.bars[0]?.beats || 4) * v.subdivision);
    return Math.min(44, Math.max(17, want));
  }

  function draw() {
    const same = v && v.section.bar === look().section.bar && v.section.beat === look().section.beat;
    const was = same ? scroller.scrollLeft : 0; const before = same ? { total: total(), steps: v.subdivision, sec: all[at.cell]?.at } : null;
    v = look(); all = cells(v.section, v.subdivision);
    if (!wide) { zoom = fit(); wide = zoom * v.subdivision; }
    zoom = cellWidth(wide, v.subdivision);
    inner.style.setProperty('--w', `${total()}px`);
    inner.style.setProperty('--cell', `${zoom}px`);
    fill(marks, v.section.bars.flatMap((b) => Array.from({ length: b.beats }, (_, i) => {
      const x = b.start - v.section.start + i * b.beat_seconds;
      return x < -0.001 || x >= v.section.duration - 0.001 ? null : h('i', { class: i ? '' : 'bar', style: `left:${xOf(x)}px` });
    })).filter(Boolean));
    fill(ruler, v.section.bars.map((b) => {
      const x = Math.max(0, b.start - v.section.start);
      return h('span', { style: `left:${xOf(x)}px` }, b.start < v.section.start - 0.001 ? `${b.bar + v.countIn}.${v.section.beat}` : String(b.bar + v.countIn),
        zoom * v.subdivision >= 48 && Array.from({ length: b.beats - 1 }, (_, i) => { const y = b.start - v.section.start + (i + 1) * b.beat_seconds; return y > x + 0.001 && y < v.section.duration - 0.001 && h('small', { style: `left:${xOf(y - x)}px` }, String(i + 2)); }));
    }));
    names.clear();
    const hits = v.hits.reduce((map, x) => { (map[x.drum] ||= []).push(x); return map; }, {});
    fill(rows, v.drums.map((drum, r) => {
      const name = h('button', { type: 'button', class: 'dg-name', tabindex: -1, title: `Hear the ${drumName(drum).toLowerCase()}`, onclick: () => onHear(drum) }, drumName(drum));
      names.set(drum, name);
      return h('div', { class: `dg-row${v.fixed(drum) ? ' fixed' : ''}` }, name,
        h('div', { class: 'dg-track', onclick: (event) => press(event, r) }, (hits[drum] || []).map((x, i, row) => {
          const from = xOf(dueAt(v.section, x.bar, x.beat)); const next = row[i + 1]; const wide = Math.min(zoom - 3, next ? xOf(dueAt(v.section, next.bar, next.beat)) - from - 2 : zoom);
          const on = v.picked && v.picked.key === x.key;
          return h('span', { class: `dg-hit ${x.state}${on ? ' on' : ''}`, onpointerdown: (event) => grab(event, x, r), style: `left:${from}px;width:${Math.max(6, wide)}px;--v:${Math.round(20 + 80 * Math.min(1, x.loud / 127))}%` },
            h('b'), x.state === 'new' && h('em', {}, '+'), x.state === 'gone' && h('em', {}, '×'), x.state === 'louder' && h('em', {}, '~'));
        })));
    }));
    waveRow.hidden = v.waveNote === null;
    at.row = Math.min(at.row, v.drums.length - 1); at.cell = Math.min(at.cell, all.length - 1);
    // Another grid: the same moment stays under the eye, and under the cursor.
    const regrid = before && before.steps !== v.subdivision;
    if (regrid && before.sec !== undefined) at.cell = cellAt(before.sec);
    scroller.scrollLeft = regrid ? was * (total() / before.total) : was;
    place(false); drawWave(); mark(v.loop);
  }
  function mark(loop) {
    band.hidden = !loop;
    if (loop) { band.style.left = `${nameWidth() + loop.from * total()}px`; band.style.width = `${(loop.to - loop.from) * total()}px`; }
  }

  // Ctrl and the wheel zoom about the pointer, alt and the wheel slide along.
  let turned = 1; let turning = null;
  scroller.addEventListener('wheel', (event) => {
    const turn = v && wheelMove(event, scroller.clientWidth - nameWidth());
    if (!turn) return;
    event.preventDefault();
    if (turn.slide !== undefined) { scroller.scrollLeft += turn.slide; return; }
    // Every row is built again, so the turns of one frame are done at once.
    turned *= turn.zoom;
    const x = Math.max(0, event.clientX - scroller.getBoundingClientRect().left - nameWidth());
    if (turning === null) requestAnimationFrame(() => {
      const at = (scroller.scrollLeft + turning) / total();
      zoom = Math.min(ZOOMS[ZOOMS.length - 1], Math.max(14, zoom * turned)); wide = zoom * v.subdivision;
      turned = 1; draw();
      scroller.scrollLeft = at * total() - turning; turning = null; drawWave();
    });
    turning = x;
  }, { passive: false });

  // the cursor ---------------------------------------------------------------------------
  const under = (r = at.row, c = at.cell) => {
    const drum = v.drums[r]; const cell = all[c]; let best = null; let far = NEAR * step();
    for (const x of v.hits) if (x.drum === drum) { const d = Math.abs(dueAt(v.section, x.bar, x.beat) - cell.at); if (d < far) { far = d; best = x; } }
    return best;
  };
  function say() {
    const cell = all[at.cell]; const x = under();
    if (!cell || !v.drums.length) return '';
    const what = !x ? 'empty' : x.state === 'gone' ? 'taken out' : loudness(x.loud) + (x.state === 'new' ? ', new' : '');
    return `${drumName(v.drums[at.row])}, bar ${cell.bar + v.countIn}, ${sayBeat(cell.beat, v.subdivision)}: ${what}`;
  }
  function place(speak = true) {
    const cell = all[at.cell]; const row = rows.children ? rows.children[at.row] : null;
    cursor.hidden = !cell || !row;
    if (cursor.hidden) return;
    cursor.style.top = `${row.offsetTop}px`; cursor.style.left = `${nameWidth() + xOf(cell.at)}px`;
    cursor.setAttribute('aria-label', say());
    if (speak) live.textContent = say();
  }
  function show() {
    const x = xOf(all[at.cell].at); const wide = scroller.clientWidth - nameWidth();
    if (x < scroller.scrollLeft + zoom) scroller.scrollLeft = x - 2 * zoom;
    else if (x > scroller.scrollLeft + wide - 2 * zoom) scroller.scrollLeft = x - wide + 3 * zoom;
  }
  function use(r, c, sec) {
    at = { row: r, cell: c }; touched = Date.now();
    const drum = v.drums[r]; let hit = under();
    if (sec !== undefined) {   // two hits closer than a step: the one under the finger
      for (const x of v.hits) if (x.drum === drum && (!hit || Math.abs(dueAt(v.section, x.bar, x.beat) - sec) < Math.abs(dueAt(v.section, hit.bar, hit.beat) - sec)) && Math.abs(dueAt(v.section, x.bar, x.beat) - sec) < NEAR * step()) hit = x;
    }
    if (hit) onPick(hit); else if (!v.fixed(drum)) onAdd({ bar: all[c].bar, beat: all[c].beat, drum });
    place();
  }
  /** Drag a hit along its row, or onto another drum's. It lands on a step of the grid, so a finer
   *  grid moves it less. */
  let dragged = false;
  function grab(event, hit, r) {
    if (event.button || hit.state === 'gone' || v.fixed(hit.drum)) return;
    const el = event.currentTarget; const x0 = event.clientX; const y0 = event.clientY; const sec = dueAt(v.section, hit.bar, hit.beat); let cell = null; let row = r;
    // The row under the pointer, when a hit can go there.
    const rowAt = (y) => [...rows.children].findIndex((one, i) => { const box = one.getBoundingClientRect(); return y >= box.top && y < box.bottom && !v.fixed(v.drums[i]); });
    const move = (e) => {
      if (cell === null && Math.abs(e.clientX - x0) < 5 && Math.abs(e.clientY - y0) < 8) return;       // a press that trembles is a press
      cell = cellAt(sec + ((e.clientX - x0) / total()) * v.section.duration);
      const under = rowAt(e.clientY); if (under >= 0) row = under;
      touched = Date.now(); el.style.left = `${xOf(all[cell].at)}px`; el.classList.add('moving');
      el.style.transform = row === r ? '' : `translateY(${rows.children[row].offsetTop - rows.children[r].offsetTop}px)`;
    };
    const done = (e) => {
      el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', done); el.removeEventListener('pointercancel', done);
      if (cell === null) return;
      dragged = true; setTimeout(() => { dragged = false; }, 0);        // the click that follows is not a press
      if (e.type === 'pointercancel') { draw(); return; }
      at = { row, cell }; onMove(hit, { bar: all[cell].bar, beat: all[cell].beat, drum: v.drums[row] }); place();
    };
    el.setPointerCapture?.(event.pointerId);
    el.addEventListener('pointermove', move); el.addEventListener('pointerup', done); el.addEventListener('pointercancel', done);
  }
  function press(event, r) {
    if (dragged) return;
    const sec = ((event.clientX - event.currentTarget.getBoundingClientRect().left) / total()) * v.section.duration;
    // A tap means the step it is in, and a hit is drawn from its step to the right.
    use(r, cellAt(sec - step() / 2), sec - step() / 2);
    cursor.focus({ preventScroll: true });
  }
  cursor.addEventListener('click', () => use(at.row, at.cell));
  cursor.addEventListener('keydown', (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const perBeat = v.subdivision; const move = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0], PageUp: [0, -4 * perBeat], PageDown: [0, 4 * perBeat], Home: [0, -1e6], End: [0, 1e6] }[event.key];
    if (move && event.shiftKey && Math.abs(move[0] || move[1]) === 1) {   // Shift and an arrow takes the hit with it
      event.preventDefault(); const hit = under(); const row = at.row + move[0]; const cell = at.cell + move[1];
      if (hit && all[cell] && v.drums[row] && hit.state !== 'gone' && !v.fixed(hit.drum) && !v.fixed(v.drums[row])) { at = { row, cell }; onMove(hit, { bar: all[cell].bar, beat: all[cell].beat, drum: v.drums[row] }); place(); show(); }
      return;
    }
    if (move) {
      event.preventDefault(); touched = Date.now();
      at = { row: Math.max(0, Math.min(v.drums.length - 1, at.row + move[0])), cell: Math.max(0, Math.min(all.length - 1, at.cell + move[1])) };
      place(); show(); rows.children[at.row].scrollIntoView({ block: 'nearest' });
      return;
    }
    if (onKey(event.key, under())) { event.preventDefault(); place(); }
  });

  // the picture of the original --------------------------------------------------------------
  /** A press on the picture plays from there. */
  canvas.addEventListener('click', (event) => {
    if (dragged) return;
    onSeek(Math.min(1, Math.max(0, (scroller.scrollLeft + event.clientX - canvas.getBoundingClientRect().left) / total())));
  });
  // Dragging along the bar numbers or the picture selects what goes round; a press on a bar
  // number takes that bar.
  const secAt = (from, event) => ((event.clientX - from) / total()) * v.section.duration;
  function select(event, origin) {
    if (event.button) return;
    const el = event.currentTarget; const x0 = event.clientX; const left = origin(); let loop = null;
    const move = (e) => {
      if (!loop && Math.abs(e.clientX - x0) < 5) return;
      loop = loopSpan(v.section, secAt(left, event), secAt(left, e)); touched = Date.now(); mark(loop);
    };
    const done = (e) => {
      el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', done); el.removeEventListener('pointercancel', done);
      if (e.type === 'pointercancel') { mark(v.loop); return; }
      if (!loop && el === ruler) {
        const sec = secAt(left, event);
        const bar = [...v.section.bars].reverse().find((b) => b.start - v.section.start <= sec) || v.section.bars[0];
        const from = Math.max(0, bar.start - v.section.start);
        loop = loopSpan(v.section, from, bar.start - v.section.start + bar.beats * bar.beat_seconds);
      }
      if (!loop) return;
      dragged = true; setTimeout(() => { dragged = false; }, 0);
      onLoop(loop);
    };
    el.setPointerCapture?.(event.pointerId);
    el.addEventListener('pointermove', move); el.addEventListener('pointerup', done); el.addEventListener('pointercancel', done);
  }
  ruler.addEventListener('pointerdown', (event) => { const left = ruler.getBoundingClientRect().left; select(event, () => left); });
  canvas.addEventListener('pointerdown', (event) => { const left = canvas.getBoundingClientRect().left - scroller.scrollLeft; select(event, () => left); });
  function drawWave() {
    if (waveRow.hidden || !v) return;
    waveName.textContent = v.waveNote || 'Original';
    const wide = Math.max(50, scroller.clientWidth - nameWidth()); const high = WAVE_HIGH; const dpr = globalThis.devicePixelRatio || 1;
    if (canvas.width !== Math.round(wide * dpr)) { canvas.width = Math.round(wide * dpr); canvas.height = high * dpr; canvas.style.width = `${wide}px`; canvas.style.height = `${high}px`; }
    const g = canvas.getContext('2d'); if (!g.clearRect) return;
    g.clearRect(0, 0, canvas.width, canvas.height);
    if (!v.wave) return;
    g.fillStyle = '#9d92e0';
    const { low, high: up, top } = v.wave; const n = low.length; const from = scroller.scrollLeft; const w = total();
    for (let px = 0; px < canvas.width; px += 1) {
      const a = Math.floor(((from + px / dpr) / w) * n); const b = Math.max(a + 1, Math.floor(((from + (px + 1) / dpr) / w) * n));
      if (a >= n) break;
      let lo = 0; let hi = 0;
      for (let i = a; i < b && i < n; i += 1) { lo = Math.min(lo, low[i]); hi = Math.max(hi, up[i]); }
      const [y, tall] = waveBar(lo, hi, top, canvas.height);
      g.fillRect(px, y, 1, tall);
    }
  }
  let asked = false;
  scroller.addEventListener('scroll', () => { if (!asked) { asked = true; requestAnimationFrame(() => { asked = false; drawWave(); }); } });
  for (const kind of ['pointerdown', 'wheel', 'touchmove']) scroller.addEventListener(kind, () => { touched = Date.now(); }, { passive: true });

  return {
    el, draw, place, all: more,
    resize() { if (v) { place(false); drawWave(); } },
    /** A new section starts at its first beat. */
    start() { at = { row: at.row, cell: 0 }; zoom = zoom || null; scroller.scrollLeft = 0; draw(); },
    zoom(by) {
      const mid = (scroller.scrollLeft + (scroller.clientWidth - nameWidth()) / 2) / total();
      const next = by > 0 ? ZOOMS.find((z) => z > zoom + 0.5) : [...ZOOMS].reverse().find((z) => z < zoom - 0.5);
      if (!next) return;
      zoom = next; wide = next * v.subdivision; draw();
      scroller.scrollLeft = mid * total() - (scroller.clientWidth - nameWidth()) / 2; drawWave();
    },
    /** The line that shows where it is playing. It turns the page unless somebody is looking. */
    head(part) {
      head.hidden = part === null;
      if (part === null || !v) return;
      const x = part * total();
      head.style.transform = `translateX(${nameWidth() + x}px)`;
      const wide = scroller.clientWidth - nameWidth();
      if (Date.now() - touched > 4000 && (x < scroller.scrollLeft || x > scroller.scrollLeft + wide - 8)) scroller.scrollLeft = Math.max(0, x - 8);
    },
    /** Keep the row that is being worked on above whatever covers the bottom of the screen. */
    clear(top) { const row = rows.children[at.row]; const under = row ? row.getBoundingClientRect().bottom - top + 6 : 0; if (under > 0) el.closest('dialog').scrollBy(0, under); },
    bar: () => all[at.cell]?.bar, beat: () => all[at.cell]?.beat, focus: () => cursor.focus({ preventScroll: true }),
  };
}

/** Lowest and highest of each few samples, once for a whole recording. */
export function outlineOf(buffer, points = 12000) {
  const data = buffer.getChannelData(0); const n = Math.min(points, data.length); const low = new Float32Array(n); const high = new Float32Array(n); let top = 0;
  for (let i = 0; i < n; i += 1) {
    let lo = 0; let hi = 0;
    for (let j = Math.floor(i * data.length / n), end = Math.floor((i + 1) * data.length / n); j < end; j += 1) { if (data[j] < lo) lo = data[j]; if (data[j] > hi) hi = data[j]; }
    low[i] = lo; high[i] = hi; top = Math.max(top, hi, -lo);
  }
  return { low, high, top };
}
