// Tempo, bar 1 and sections by ear, without the screen: the arithmetic, what may be saved and
// what a change sets off. Pure. A position is counted in beats from bar 1 beat 1, which is 0.
import { countInSeconds, rulerBar } from '../lib/clock.js';
import { plural } from '../lib/state.js';

export function signature(facts) {
  const [num, den] = String((facts && facts.time_signature) || '4/4').split('/').map(Number);
  return num > 0 && den > 0 ? { num, den } : { num: 4, den: 4 };
}

// The grid ---------------------------------------------------------------------------------
/** Beats <-> seconds in one audio file. Two or more `anchors` ({bar, beat, at}, measured in
 *  that file) follow the band; otherwise it is a steady click from `barOne`. */
export function makeGrid({ bpm, num, den, barOne = 0, anchors = [] }) {
  const step = (60 / bpm) * (4 / den);
  const points = anchors.length > 1 ? anchors.map((a) => [(a.bar - 1) * num + a.beat - 1, a.at]) : null;
  const between = (list, x, from, to) => {
    let hi = list.findIndex((p) => p[from] > x);
    if (hi < 0) hi = list.length - 1;
    const a = list[Math.max(0, hi - 1)]; const b = list[Math.max(1, hi)];
    return a[to] + ((x - a[from]) * (b[to] - a[to])) / (b[from] - a[from]);
  };
  return {
    num, step, steady: !points,
    timeAt: (k) => (points ? between(points, k, 0, 1) : barOne + k * step),
    beatAt: (t) => (points ? between(points, t, 1, 0) : (t - barOne) / step),
  };
}

const tidy = (n) => Math.round(n * 1000) / 1000;
export const toBar = (k, num) => {
  const bar = Math.floor(tidy(k) / num);
  return { bar: bar + 1, beat: tidy(k - bar * num + 1) };
};
export const toBeats = (p, num) => (Number(p.bar) - 1) * num + Number(p.beat || 1) - 1;

/** "bar 22 beat 3", on Reaper's ruler. */
export function sayPosition(p, facts) {
  return `bar ${rulerBar(p.bar, facts)}${Number(p.beat || 1) !== 1 ? ` beat ${tidy(Number(p.beat))}` : ''}`;
}

/** The parts of the file that sound between `from` and `to` seconds after pressing play. */
export function heard(start, loop, from, to) {
  const out = [];
  let t = from;
  while (t < to - 1e-9 && out.length < 1000) {
    const raw = start + t;
    let at = raw; let end = Infinity;
    if (loop && start < loop.to) {
      const over = raw - loop.to; const long = loop.to - loop.from;
      if (over >= -1e-9) at = loop.from + Math.max(0, over - Math.floor(over / long + 1e-9) * long);
      end = t + loop.to - at;
    }
    const stop = Math.min(to, end);
    out.push({ after: t, from: at, to: at + stop - t });
    t = stop;
  }
  return out;
}

// Tapping ----------------------------------------------------------------------------------
export const FEWEST_TAPS = 8;

function line(points) {
  const n = points.length;
  const mx = points.reduce((s, p) => s + p[0], 0) / n; const my = points.reduce((s, p) => s + p[1], 0) / n;
  const sxx = points.reduce((s, p) => s + (p[0] - mx) ** 2, 0);
  const slope = points.reduce((s, p) => s + (p[0] - mx) * (p[1] - my), 0) / sxx;
  const off = points.map((p) => p[1] - my - slope * (p[0] - mx));
  const sd = Math.sqrt(off.reduce((s, r) => s + r * r, 0) / Math.max(1, n - 2));
  return { slope, off, sd, error: sd / Math.sqrt(sxx) };
}
const median = (list) => { const s = [...list].sort((a, b) => a - b); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/** Give every tap the number of its beat. A beat somebody missed leaves a gap; a tap that is
 *  nowhere near a beat is left out and does not push the later ones along. */
function count(times, period, first) {
  const out = [[0, times[first]]];
  for (let i = first + 1; i < times.length; i += 1) {
    const [n, t] = out[out.length - 1];
    const beats = (times[i] - t) / period;
    const near = Math.round(beats);
    if (near >= 1 && Math.abs(beats - near) <= 0.25) out.push([n + near, times[i]]);
  }
  return out;
}

/** The tempo of `times` (seconds), or null with too few of them. `quarters` is how many
 *  quarter notes one tap is, since BPM counts quarter notes here as it does in Reaper. */
export function tapTempo(times, quarters = 1) {
  if (times.length < FEWEST_TAPS) return null;
  const period = median(times.slice(1).map((t, i) => t - times[i]));
  if (!(period > 0)) return null;
  let taps = [0, 1, 2, 3].map((first) => count(times, period, first)).reduce((a, b) => (b.length > a.length ? b : a));
  if (taps.length < FEWEST_TAPS) return null;
  let fit = line(taps);
  const limit = Math.max(0.04, 3 * 1.4826 * median(fit.off.map(Math.abs)));
  const kept = taps.filter((_, i) => Math.abs(fit.off[i]) <= limit);
  if (kept.length >= FEWEST_TAPS && kept.length < taps.length) { taps = kept; fit = line(taps); }
  const bpm = (60 / fit.slope) * quarters;
  return { bpm, plusMinus: Math.max(0.01, (2 * fit.error * bpm) / fit.slope), spreadMs: fit.sd * 1000,
    used: taps.length, dropped: times.length - taps.length };
}

/** What one tap stands for, the likely one first. */
export function tapKinds({ num, den }) {
  const quarter = { quarters: 1, label: 'a quarter note' };
  if (den === 4) return [quarter, { quarters: 2, label: 'a half note' }];
  const beat = { quarters: 4 / den, label: den === 8 ? 'an eighth note' : `one beat of ${num}/${den}` };
  return den === 8 && num % 3 === 0 && num > 3 ? [{ quarters: 1.5, label: 'a dotted quarter, three eighths' }, beat] : [beat, quarter];
}

/** The steady tempo that puts the nearest beat at `seconds`; null close to the start, where it
 *  would say nothing. */
export function tempoFromBeat(grid, seconds, bpm) {
  const now = grid.beatAt(seconds);
  const beat = Math.round(now);
  if (!grid.steady || beat < 4 * grid.num) return null;
  return { bpm: (bpm * beat) / now, beat, off: now - beat };
}

/** How many seconds apart two tempos are at the end of the song. */
export function slip(a, b, facts) {
  const { num, den } = signature(facts);
  const beats = (Number(facts.bars) || 80) * num * (4 / den);
  return Math.abs(60 / a - 60 / b) * beats;
}
export const showBpm = (n) => String(Number(Number(n).toFixed(2)));

// What a change sets off ---------------------------------------------------------------------
const AGAIN = {
  tempo: {
    drums: 'The drum part has to be built again and checked.',
    backing: 'If the backing track does not play at the new tempo, it needs a new mix.',
    count_in: 'The count-in has to be made again.',
    lyrics: 'The words are timed in seconds, so they drift away if the music gets faster or slower.',
    video: 'The video has to be made again.',
    pedal: 'The pedal changes file has to be made again.',
  },
  count_in: {
    count_in: 'The count-in has to be made again.',
    video: 'The video starts with the count-in, so it has to be made again.',
  },
  bars: { drums: 'The drum part has to be built again if it plays past the last bar.' },
  sections: { drums: 'The drum part is built section by section, so it has to be built again.' },
};

/** What saving `changed` will ask of the band, as sentences, before anybody saves it. */
export function consequences(song, changed) {
  const there = new Map((song.pieces || []).filter((p) => p.state !== 'missing').map((p) => [p.key, p]));
  const kinds = [['bpm', 'tempo'], ['time_signature', 'tempo'], ['count_in_bars', 'count_in'], ['bars', 'bars'], ['sections', 'sections']]
    .filter(([name]) => name in changed).map(([, kind]) => kind);
  const out = [];
  for (const kind of new Set(kinds)) for (const [key, text] of Object.entries(AGAIN[kind])) if (there.has(key) && there.get(key).outputs?.length) out.push(text);
  const drums = (there.get('drums')?.outputs || []).map((o) => o.path);
  if (kinds.includes('tempo') && drums.includes('midi/drums-raw.mid')) out.push('The drum hits found in the recording stay where they were played while the bars move under them, so many land on another step. After a real change of tempo, have them written out from the recording again.');
  if (Array.isArray(changed.sections) && changed.sections.length < 2 && drums.includes('midi/drums-consolidated.mid')) out.push('The sections were evened out, and with only one section that cannot be done. The drum part goes back to how it was played, with its fills and its slips.');
  if ('count_in_bars' in changed && there.has('lyrics')) {
    const by = countInSeconds({ ...song.facts, ...changed }) - countInSeconds(song.facts);
    if (Math.abs(by) > 0.001) out.push(`The words are timed from the first click, so every line will come ${Math.abs(by).toFixed(1)} seconds too ${by > 0 ? 'early' : 'late'} until they are moved.`);
  }
  // Changing the key, the tuning or the length moves the approvals as well: everything rests on the facts.
  const approved = kinds.length || 'key' in changed || 'tuning' in changed ? (song.pieces || []).filter((p) => p.state === 'approved') : [];
  if (approved.length) out.push(`Done now, and will ask to be checked again: ${approved.map((p) => p.title).join(', ')}.`);
  return [...new Set(out)];
}

// Sections -----------------------------------------------------------------------------------
let made = 0;
// Rows are kept in drafts, so an id must not come back after the page is loaded again.
const newId = () => `s${Date.now().toString(36)}-${made += 1}`;
const place = (s) => ({ bar: Number(s.bar), beat: Number(s.beat) || 1 });
const same = (a, b) => a.bar === b.bar && a.beat === b.beat;

/** Rows to edit. `was` is where the section is in the saved song; null for a new one. */
export const toRows = (sections) => (sections || []).map((s) => ({ id: newId(), name: s.name, ...place(s), was: place(s), gone: false }));
export const newRow = (name, position) => ({ id: newId(), name, ...place(position), was: null, gone: false });
export const live = (rows) => rows.filter((r) => !r.gone).sort((a, b) => a.bar - b.bar || a.beat - b.beat);

const plain = (sections) => JSON.stringify((sections || []).map((s) => [s.name.trim(), Number(s.bar), Number(s.beat) || 1]).sort((a, b) => a[1] - b[1] || a[2] - b[2]));
export const changedSections = (rows, sections) => plain(live(rows)) !== plain(sections);
export const sameSections = (a, b) => plain(a) === plain(b);
export const toSend = (rows) => live(rows).map((r) => ({ name: r.name.trim(), bar: r.bar, beat: r.beat, was: r.was }));

/** Somebody else saved the sections while I had changes of my own: both together. What I
 *  touched stays mine, everything else is theirs. */
export function rebase(base, rows, theirs) {
  const olds = base.map(place);
  const free = theirs.filter((t) => !olds.some((o) => same(o, place(t))));
  const nowOf = base.map((b) => theirs.find((t) => same(place(t), place(b)))
    || (free.filter((t) => t.name === b.name).length === 1 ? free.find((t) => t.name === b.name) : null));
  const out = []; const used = new Set();
  for (const row of rows) {
    const i = row.was ? olds.findIndex((o) => same(o, row.was)) : -1;
    if (i < 0) { out.push({ ...row, was: null }); continue; }
    const now = nowOf[i];
    if (now) used.add(now);
    const touched = row.gone || row.name !== base[i].name || !same(row, olds[i]);
    if (!touched) { if (now) out.push({ ...row, name: now.name, ...place(now), was: place(now) }); continue; }
    if (now) out.push({ ...row, was: place(now) });
    else if (!row.gone) out.push({ ...row, was: null });
  }
  return [...out, ...toRows(theirs.filter((t) => !used.has(t)))];
}

/** What stops these rows from being saved: {row id: sentence}. */
export function sectionProblems(rows, facts) {
  const { num } = signature(facts);
  const bad = {}; const seen = new Map();
  for (const r of live(rows)) {
    const at = `${r.bar}:${r.beat}`;
    if (!r.name.trim()) bad[r.id] = 'Give this section a name.';
    else if (!Number.isInteger(r.bar) || r.bar < 1) bad[r.id] = `The first bar of the song is ${rulerBar(1, facts)}.`;
    else if (!(r.beat >= 1 && r.beat < num + 1)) bad[r.id] = `A bar here has ${num} beats.`;
    else if (Number(facts.bars) > 0 && r.bar > Number(facts.bars)) bad[r.id] = `The band stops at bar ${rulerBar(facts.bars, facts)}.`;
    else if (seen.has(at)) bad[r.id] = `${seen.get(at)} starts there too. Move one of them.`;
    seen.set(at, r.name);
  }
  return bad;
}

const loose = (name) => name.trim().toLowerCase().replace(/[\s_-]+/g, '-');
/** What a name means next to the others, or ''. */
export function nameNote(row, rows) {
  const name = row.name.trim();
  if (!name) return '';
  const others = live(rows).filter((r) => r.id !== row.id);
  const twins = others.filter((r) => r.name.trim() === name).length;
  if (twins) return `Used ${twins + 1} times, so ${twins === 1 ? 'both' : `all ${twins + 1}`} are played exactly the same.`;
  const near = others.find((r) => loose(r.name) === loose(name));
  return near ? `Written differently from "${near.name.trim()}", so it counts as another part.` : '';
}

/** How long each section is, {row id: "8 bars 2 beats"}: to where the next one starts, and for
 *  the last to the end of the last bar, when somebody has said which that is. */
export function sectionLengths(rows, facts) {
  const { num } = signature(facts); const all = live(rows); const out = {};
  all.forEach((row, i) => {
    const end = all[i + 1] ? toBeats(all[i + 1], num) : Number(facts.bars) * num;
    const long = tidy(end - toBeats(row, num));
    if (!(long > 0)) return;
    const bars = Math.floor(long / num); const beats = tidy(long - bars * num);
    out[row.id] = [bars && plural(bars, 'bar'), beats && plural(beats, 'beat')].filter(Boolean).join(' ');
  });
  return out;
}

/** What goes away with a section, beyond its name. */
export function drumSettings(section) {
  const said = [section.backbeat && 'how the backbeat is played', section.hats && 'the hi-hat pattern',
    section.voicing && Object.keys(section.voicing).length && 'which cymbals it uses'].filter(Boolean);
  return said.length ? `This section also says ${said.join(' and ')}. Deleting it drops that.` : '';
}
export const sectionCount = (rows) => plural(live(rows).length, 'section');
