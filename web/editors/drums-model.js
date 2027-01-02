// What somebody changed on the drum grid, without a page: the part as the server gave it, the
// changes on top, and how those become the edits the server takes. Musical bars throughout.
import { inOrder } from '../lib/kit.js';

export const key = (bar, beat, drum) => `${bar}|${Number(beat).toFixed(3)}|${drum}`;
export const unkey = (k) => { const [bar, beat, drum] = k.split('|'); return { bar: Number(bar), beat: Number(beat), drum }; };
const placeKey = (s) => `${s.bar}|${Number(s.beat).toFixed(3)}`;
const UNDO = 200;
/** One request holds this many changes at most (256 KB), so a whole new part goes in a few. */
export const BATCH = 1800;
/** The page from the top down. The grid follows the play buttons with nothing between, so both are
 *  on one screen; what explains them is read once and goes underneath. What was just done is said
 *  in `bottom`, which stays on screen. */
export const FRAME = ['nav', 'behind', 'play', 'grid', 'same', 'keep', 'volumes', 'tools', 'notes', 'whole', 'help', 'bottom'];
export const KINDS = { hats: '', voicing: {}, backbeat: '' };

export class DrumModel {
  constructor(page, draft) {
    this.over = {};      // key -> 0 (taken out) or how loud
    this.swaps = {};     // key of the new drum -> the drum it replaced
    this.parts = {};     // place of a section -> how it is played, where that was changed
    this.past = []; this.future = [];
    this.setPage(page);
    if (draft) this.restore(draft);
  }

  /** The part as it is on the server now, or as it would be with other section settings
   *  (`preview`). The changes stay on top; those that are true already fall away. */
  setPage(page, { preview = false } = {}) {
    if (!preview) this.page = page;
    this.sections = page.sections;
    this.base = new Map();
    for (const s of page.sections) for (const [bar, beat, drum, loud] of s.hits) this.base.set(key(bar, beat, drum), loud);
    const places = new Set((this.page.sections || []).filter((s) => s.marked).map(placeKey));
    for (const p of Object.keys(this.parts)) if (!places.has(p)) delete this.parts[p];
    if (!preview) for (const s of this.page.sections) this.setPart(s, {});
    this.prune();
    this.typical = null;
  }

  prune() {
    for (const [k, loud] of Object.entries(this.over)) if ((this.base.get(k) || 0) === loud) delete this.over[k];
    for (const k of Object.keys(this.swaps)) if (!this.over[k]) delete this.swaps[k];
  }

  // looking ------------------------------------------------------------------------------
  /** The whole song as one long section, made again only when the sections are. */
  whole() {
    if (this.wholeOf !== this.sections) { this.wholeOf = this.sections; this.asOne = wholeSong(this.sections, this.page.whole?.clips); }
    return this.asOne;
  }
  /** What the player hits in a section, each at its seconds from the start of it. */
  due(s) { return this.hits(s).map((x) => ({ at: dueAt(s, x.bar, x.beat), drum: x.drum, loud: x.loud })); }
  /** The section a place falls in. */
  home(bar, beat) { return this.sections.find((s) => this.inSection(s, bar, beat)); }
  loud(k) { return this.over[k] ?? this.base.get(k) ?? 0; }
  state(k) {
    if (!(k in this.over)) return '';
    if (!this.over[k]) return 'gone';
    return this.base.has(k) ? 'louder' : 'new';
  }
  inSection(s, bar, beat) {
    const from = bar > s.bar || (bar === s.bar && beat >= s.beat - 0.002);
    return from && (bar < s.end_bar || (bar === s.end_bar && beat < s.end_beat - 0.002));
  }
  /** Every hit of a section as it is now, in order; `gone` ones too when asked. */
  hits(s, { gone = false } = {}) {
    const out = [];
    const take = (k) => {
      const at = unkey(k); const loud = this.loud(k);
      if ((loud || (gone && this.base.has(k))) && this.inSection(s, at.bar, at.beat)) out.push({ ...at, key: k, loud, was: this.base.get(k) || 0, state: this.state(k) });
    };
    for (const [bar, beat, drum] of s.hits) take(key(bar, beat, drum));
    for (const k of Object.keys(this.over)) if (!this.base.has(k)) take(k);
    return out.sort((a, b) => a.bar - b.bar || a.beat - b.beat || a.drum.localeCompare(b.drum));
  }
  drums() {
    const all = new Set();
    for (const k of this.base.keys()) all.add(unkey(k).drum);
    for (const [k, loud] of Object.entries(this.over)) if (loud) all.add(unkey(k).drum);
    return all;
  }
  /** How loud this drum usually is in this song. */
  usual(drum) {
    if (!this.typical) {
      this.typical = {};
      for (const [k, loud] of this.base) (this.typical[unkey(k).drum] ||= []).push(loud);
    }
    const all = (this.typical[drum] || []).slice().sort((a, b) => a - b);
    return all.length ? all[Math.floor(all.length / 2)] : 96;
  }
  /** How many things a person did: another drum for a hit is one, though it moves two. */
  changes(s) { return this.edits().filter((e) => !s || this.inSection(s, e.bar, e.beat)).length + (s ? Number(placeKey(s) in this.parts) : Object.keys(this.parts).length); }
  get dirty() { return this.changes() > 0; }

  // sections of one name -----------------------------------------------------------------
  twins(s) { return s.marked ? this.sections.filter((o) => o !== s && o.marked && o.name === s.name) : []; }
  /** The same place in another section: so many beats after its start. Null when it is over by
   *  then. */
  across(from, to, bar, beat) {
    const beats = (n) => { const b = from.bars.find((x) => x.bar === n); return b ? b.beats : 4; };
    let left = beat - from.beat;
    for (let n = from.bar; n < bar; n += 1) left += beats(n);
    let at = to.bar; left += to.beat - 1;
    for (;;) {
      const has = to.bars.find((x) => x.bar === at);
      if (!has) return null;
      if (left < has.beats - 0.002) break;
      left -= has.beats; at += 1;
    }
    const place = { bar: at, beat: Math.round((left + 1) * 1000) / 1000 };
    return this.inSection(to, place.bar, place.beat) ? place : null;
  }

  // changing -----------------------------------------------------------------------------
  #put(bar, beat, drum, loud) {
    const k = key(bar, beat, drum);
    if ((this.base.get(k) || 0) === loud) delete this.over[k]; else this.over[k] = loud;
    if (!loud) delete this.swaps[k];
  }
  #everywhere(s, others, bar, beat, fn) {
    fn(bar, beat);
    for (const o of others) { const at = this.across(s, o, bar, beat); if (at) fn(at.bar, at.beat); }
  }
  /** Add a hit, take it out (0), or change how loud it is, here and in `others`. */
  set(s, { bar, beat, drum }, loud, others = []) {
    this.#remember();
    this.#everywhere(s, others, bar, beat, (b, t) => {
      if (loud || this.loud(key(b, t, drum))) this.#put(b, t, drum, loud);
    });
  }
  /** The hit dragged to `to` ({bar, beat, drum}). On its own row it stays as loud; on another
   *  drum it is as loud as that drum is played, as "Change to" does. */
  move(s, { bar, beat, drum }, to, others = []) {
    const onto = to.drum || drum;
    if (key(bar, beat, drum) === key(to.bar, to.beat, onto)) return;
    if (onto !== drum && bar === to.bar && beat === to.beat) { this.swap(s, { bar, beat, drum }, onto, others); return; }
    this.#remember();
    for (const one of [s, ...others]) {
      const from = one === s ? { bar, beat } : this.across(s, one, bar, beat);
      const due = one === s ? to : this.across(s, one, to.bar, to.beat);
      const loud = from && due ? this.loud(key(from.bar, from.beat, drum)) : 0;
      if (!loud) continue;
      this.#put(from.bar, from.beat, drum, 0);
      this.#put(due.bar, due.beat, onto, onto === drum ? loud : this.base.get(key(due.bar, due.beat, onto)) || this.usual(onto));
    }
  }
  /** Right place, wrong drum. */
  swap(s, { bar, beat, drum }, to, others = []) {
    if (to === drum) return;
    this.#remember();
    this.#everywhere(s, others, bar, beat, (b, t) => {
      const old = key(b, t, drum); const loud = this.loud(old);
      if (!loud) return;
      const first = this.swaps[old] || drum;
      this.#put(b, t, drum, 0);
      this.#put(b, t, to, this.base.get(key(b, t, to)) || this.usual(to));
      if (first !== to) this.swaps[key(b, t, to)] = first;
    });
  }
  /** Make `to` ([{bar, beat} ...], a list of places) play what `from` plays. */
  #paste(hits, clear, places) {
    const want = new Map();
    for (const hit of hits) for (const at of places(hit)) want.set(key(at.bar, at.beat, hit.drum), hit.loud);
    for (const s of this.sections) for (const hit of this.hits(s)) if (clear(hit) && !want.has(hit.key)) this.#put(hit.bar, hit.beat, hit.drum, 0);
    for (const [k, loud] of want) { const at = unkey(k); this.#put(at.bar, at.beat, at.drum, loud); }
  }
  copyBar(s, bar, bars, others = []) {
    const from = this.hits(s).filter((x) => x.bar === bar); const to = new Set(bars.filter((b) => b !== bar));
    if (!to.size) return;
    this.#remember();
    // Only what is inside this section: the half bar before it belongs to another part.
    this.#paste(from, (x) => to.has(x.bar) && this.inSection(s, x.bar, x.beat),
      (x) => [...to].map((b) => ({ bar: b, beat: x.beat })).filter((at) => this.inSection(s, at.bar, at.beat)));
    this.#mirror(s, to, others);
  }
  /** One bar onto any other bar of the song, whatever section each is in. `together` passes it on
   *  to the sections named like the ones it lands in, and `also` answers which those were. */
  copyBarTo(bar, target, { together = false } = {}) {
    const beats = this.sections.flatMap((s) => s.bars).find((b) => b.bar === target)?.beats;
    if (!beats || bar === target) return { also: [] };
    const from = this.sections.flatMap((s) => this.hits(s).filter((x) => x.bar === bar));
    // Two sections, when one of them starts in the middle of it.
    const into = this.sections.filter((s) => s.bars.some((b) => b.bar === target));
    this.#remember();
    this.#paste(from, (x) => x.bar === target, (x) => (x.beat < beats + 1 - 0.002 ? [{ bar: target, beat: x.beat }] : []));
    const also = [];
    for (const s of together ? into : []) { const twins = this.twins(s); this.#mirror(s, new Set([target]), twins); also.push(...twins); }
    return { also };
  }
  /** The bars `to` of `s` again at the same places of `others`, and nothing else there. */
  #mirror(s, to, others) {
    const now = this.hits(s).filter((x) => to.has(x.bar));
    for (const o of others) {
      this.#paste(now, (x) => { const at = this.inSection(o, x.bar, x.beat) && this.across(o, s, x.bar, x.beat); return Boolean(at) && to.has(at.bar); },
        (x) => [this.across(s, o, x.bar, x.beat)].filter(Boolean));
    }
  }
  copySection(s, others) {
    if (!others.length) return;
    this.#remember();
    const from = this.hits(s);
    for (const o of others) this.#paste(from, (x) => this.inSection(o, x.bar, x.beat), (x) => [this.across(s, o, x.bar, x.beat)].filter(Boolean));
  }
  /** Nothing in this section, and in the ones that are to be the same. */
  empty(s, others = []) {
    this.#remember();
    for (const one of [s, ...others]) for (const x of this.hits(one)) this.#put(x.bar, x.beat, x.drum, 0);
  }

  part(s) { const saved = (this.page.sections.find((x) => placeKey(x) === placeKey(s))) || s; return { hats: saved.hats, voicing: saved.voicing, backbeat: saved.backbeat, ...this.parts[placeKey(s)] }; }
  setPart(s, change, others = []) {
    if (Object.keys(change).length) this.#remember();
    for (const one of [s, ...others]) {
      const at = placeKey(one); const saved = this.page.sections.find((x) => placeKey(x) === at);
      const next = { ...this.parts[at], ...change };
      for (const name of Object.keys(next)) if (saved && JSON.stringify(saved[name]) === JSON.stringify(next[name])) delete next[name];
      if (Object.keys(next).length) this.parts[at] = next; else delete this.parts[at];
    }
  }
  partList() { return Object.entries(this.parts).map(([at, how]) => { const [bar, beat] = at.split('|').map(Number); return { bar, beat, ...how }; }); }

  // undo, drafts, saving -----------------------------------------------------------------
  snapshot() { return JSON.parse(JSON.stringify({ over: this.over, swaps: this.swaps, parts: this.parts })); }
  restore(d) { this.over = { ...d.over }; this.swaps = { ...d.swaps }; this.parts = { ...d.parts }; this.setPage(this.page); }
  #remember() { this.past.push(this.snapshot()); if (this.past.length > UNDO) this.past.shift(); this.future = []; }
  undo() { return this.#step(this.past, this.future); }
  redo() { return this.#step(this.future, this.past); }
  #step(from, to) {
    if (!from.length) return false;
    to.push(this.snapshot());
    const d = from.pop();
    this.over = d.over; this.swaps = d.swaps; this.parts = d.parts; this.prune();
    return true;
  }
  edits() {
    const out = []; const used = new Set();
    for (const [k, was] of Object.entries(this.swaps)) {
      const { bar, beat, drum } = unkey(k); const old = key(bar, beat, was);
      if (this.over[k] && !this.base.has(k) && this.over[old] === 0 && !used.has(old)) {
        out.push({ kind: 'swap-hit', bar, beat, instrument: was, swap_to: drum, velocity: this.over[k] });
        used.add(k); used.add(old);
      }
    }
    for (const [k, loud] of Object.entries(this.over)) {
      if (used.has(k)) continue;
      const { bar, beat, drum } = unkey(k);
      if (!loud) out.push({ kind: 'extra-hit', bar, beat, instrument: drum });
      else out.push({ kind: this.base.has(k) ? 'velocity' : 'missing-hit', bar, beat, instrument: drum, velocity: loud });
    }
    return out;
  }
}

/** The rows of the grid, top to bottom: `always`, and the drums of the section (`here`). `show`
 *  adds the others the part uses ('song'), or every drum there is as well ('kit'). */
export function gridRows(show, { always, here, song, kit }) {
  return inOrder(new Set([...always, ...here, ...(show ? song : []), ...(show === 'kit' ? kit : [])]));
}

/** "All": the sections end to end, as one section the grid and the player can take. `clips` are the
 *  server's recordings of the whole of it. */
export function wholeSong(sections, clips = {}) {
  const first = sections[0]; const last = sections[sections.length - 1];
  const duration = last.start + last.duration - first.start;
  const bars = new Map(sections.flatMap((s) => s.bars).map((b) => [b.bar, b]));
  return { name: 'All', all: true, marked: false, done: false, hats: '', voicing: {}, backbeat: '',
    bar: first.bar, beat: first.beat, end_bar: last.end_bar, end_beat: last.end_beat, start: first.start, duration,
    bars: [...bars.values()], hits: sections.flatMap((s) => s.hits),
    original: first.original ? { ...first.original, duration } : first.original, clips };
}

/** The places of the grid in a section: `[{bar, beat, step, at}]`, `at` in seconds from its start. */
export function cells(s, subdivision) {
  const out = [];
  for (const b of s.bars) {
    for (let step = 0; step < b.beats * subdivision; step += 1) {
      const beat = Math.round((1 + step / subdivision) * 1000) / 1000;
      const after = b.bar > s.bar || beat >= s.beat - 0.002;
      const before = b.bar < s.end_bar || beat < s.end_beat - 0.002;
      if (after && before) out.push({ bar: b.bar, beat, step, at: b.start - s.start + (step / subdivision) * b.beat_seconds });
    }
  }
  return out;
}
/** When a hit is due, in seconds from the start of its section. */
export function dueAt(s, bar, beat) {
  const b = s.bars.find((x) => x.bar === bar);
  return b ? b.start - s.start + (beat - 1) * b.beat_seconds : -1;
}

/** `run`, `shuffle` or a pattern: what is on offer for a grid of `subdivision`. */
export const HATS = [['', 'As it is'], ['run', 'Every step, no holes'], ['shuffle', 'Shuffle: first and last of each three']];
const COUNT = { 1: [''], 2: ['', 'and'], 3: ['', 'second', 'third'], 4: ['', 'e', 'and', 'a'], 6: ['', '2', '3', '4', '5', '6'] };
/** "beat 2 and": how a musician says it. */
export function sayBeat(beat, subdivision) {
  const whole = Math.floor(beat + 0.002); const step = (beat - whole) * subdivision;
  const n = Math.round(step);
  if (Math.abs(step - n) > 0.05) return `beat ${Number(beat.toFixed(2))}`;
  const word = (COUNT[subdivision] || [])[n];
  if (!n) return `beat ${whole}`;
  if (subdivision === 3) return `beat ${whole}, ${word} triplet`;
  return word ? `beat ${whole} ${word}` : `beat ${whole}, step ${n + 1}`;
}

/** What a loop selection asks to copy: the bar it begins in, to the bar after that one (0 when
 *  the song ends there). `song` is the number of every bar of the song. */
export function copyPick(section, loop, song) {
  const at = loop.from * section.duration + 0.001;
  const { bar } = [...section.bars].reverse().find((b) => b.start - section.start <= at) || section.bars[0];
  return { from: bar, to: song.includes(bar + 1) ? bar + 1 : 0 };
}

/** What is selected by a drag from `a` to `b` seconds into the section: whole beats, as parts
 *  of the section. */
export function loopSpan(section, a, b) {
  const beats = section.bars.flatMap((bar) => Array.from({ length: bar.beats }, (_, i) => bar.start - section.start + i * bar.beat_seconds))
    .filter((x) => x > 0.001 && x < section.duration - 0.001);
  const edges = [0, ...beats, section.duration];
  const lo = Math.min(a, b); const hi = Math.max(a, b);
  const from = Math.max(0, edges.findLastIndex((x) => x <= lo + 0.001));
  const to = edges.findIndex((x, i) => i > from && x >= hi - 0.001);
  return { from: edges[Math.min(from, edges.length - 2)] / section.duration, to: edges[to < 0 ? edges.length - 1 : to] / section.duration };
}

/** What the page says about the band under the new part, or null when it says nothing.
 *  `kind` is the job its button starts, null for none: when the site cannot do anything (bar 1
 *  could not be measured from this stem) the sentence still shows, and when the tempo notice
 *  already offers to write the drums out again there is not a second button for the same job. */
export function bandNotice(page) {
  const band = page.band || {};
  if (page.start !== 'recording' || !band.why || ['current', 'n/a'].includes(band.state)) return null;
  const kind = band.kind === 'drums_transcribe' && page.take_behind ? null : (band.kind || null);
  return { why: band.why, kind, params: band.params || {} };
}
