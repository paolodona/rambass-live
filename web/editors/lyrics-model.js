// The lines of a song while somebody works on them. Pure: every change takes the list and gives a
// new one back, so undo is keeping the old lists. Times are whole milliseconds on the show clock
// (the count-in included), as in lyrics.srt; null means "no time yet".

export const SHORTEST = 100;            // a line cannot be made shorter than this by hand
const JOINED = 40;                      // edges this close are one edge and move together
const HOLD = 8000;                      // a line clears by itself when nothing follows
const MAX_WORDS = 5;                    // the house style: two to five words at a time
const MAX_CHARS = 42;

let lastId = 0;
export const line = (text, start = null, end = null, more = {}) => ({ id: (lastId += 1), start, end, text, ...more });
/** Ids are only for this page; a kept draft gets new ones. */
export const revive = (cues) => cues.map((c) => ({ ...c, id: (lastId += 1) }));
export const fromServer = (cues, toShow = (s) => s) => cues.map((c) => {
  const start = Math.max(0, Math.round(toShow(c.start) * 1000));
  return line(c.text, start, Math.max(start + 1, Math.round(toShow(c.end) * 1000)));
});

// ── words into short phrases ─────────────────────────────────────────────
const words = (text) => String(text).split(/\s+/).filter(Boolean);
const HEADING = /^(ritornello|rit\.|strofa|intro|outro|chorus|verse|bridge|pre-?chorus|strumentale|instrumental)\s*\d*\s*(x\s*\d+)?\s*:?$/i;
const NAMED = /^[\w' -]{2,24}\s*\d*:$/;
const TAIL = '(m|min|maj|dim|aug|sus|add|\\d|[#b+°-])*(\\/[A-Z][a-z]{0,2}[#b]?)?';
const CHORD = new RegExp(`^\\(?([A-G]|Do|Re|Mi|Fa|Sol|La|Si|DO|RE|MI|FA|SOL|LA|SI)[#b]?${TAIL}\\)?$`);
const PLAIN = /^([A-G]|Do|Re|Mi|Fa|Sol|La|Si|DO|RE|MI|FA|SOL|LA|SI)$/;

function isHeading(text) {
  if (/^\[[^\]]*\]$/.test(text) || HEADING.test(text) || NAMED.test(text)) return true;
  const parts = words(text).filter((w) => !/^[|/%-]+$/.test(w));
  // "E" and "La" are chords and words too: alone on a line they are taken for words.
  return parts.length > 0 && parts.every((w) => CHORD.test(w)) && (parts.length > 1 || !PLAIN.test(parts[0]));
}

// A phrase does not end on one of these: the next word belongs to it.
const WEAK = new Set(('il lo la i gli le un uno una di a da in con su per tra fra e ed o ma che se non mi ti si ci vi ne del dello della dei degli delle '
  + 'al allo alla ai agli alle dal dalla nel nella sul sulla mio mia tuo tua suo sua come quando perché più '
  + 'the an of to and or but my your his her i you we my in on at for with').split(' '));

function cut(list) {
  // The cheapest way to cut a long phrase: parts of about the same size that end on a strong word.
  const best = [{ cost: 0, from: 0 }];
  for (let end = 1; end <= list.length; end += 1) {
    best[end] = { cost: Infinity, from: 0 };
    for (let from = Math.max(0, end - MAX_WORDS); from < end; from += 1) {
      const part = list.slice(from, end);
      const weak = end < list.length && WEAK.has(part.at(-1).toLowerCase().replace(/[^\p{L}]/gu, ''));
      const cost = best[from].cost + 3 + (part.length - 4) ** 2 * 0.6 + (part.length === 1 ? 8 : 0)
        + (weak ? 6 : 0) + (part.join(' ').length > MAX_CHARS ? 50 : 0);
      if (cost < best[end].cost) best[end] = { cost, from };
    }
  }
  const out = [];
  for (let end = list.length; end > 0; end = best[end].from) out.unshift(list.slice(best[end].from, end).join(' '));
  return out;
}

/** One sung line as short phrases. Breaks at punctuation first, then where it reads best. */
export function phrases(text) {
  const parts = [[]];
  let inside = false;
  for (const word of words(text)) {
    if (word.startsWith('(') && parts.at(-1).length) parts.push([]);
    parts.at(-1).push(word);
    if (word.startsWith('(')) inside = true;
    if (/\)[,;:.!?…]*$/.test(word)) inside = false;
    if (!inside && /([,;:.!?…]["'”»]*|\)[,;:.!?…]*)$/.test(word)) parts.push([]);
  }
  const out = [];
  for (const part of parts.filter((p) => p.length)) {
    const before = out.at(-1);
    // "Sì, certo" is one phrase; "CHE PALLE!" and an aside in brackets stand alone.
    if (before && /[,;:]$/.test(before.at(-1)) && !part[0].startsWith('(')
      && ((before.length === 1 && part.length > MAX_WORDS)      // one word before a long part is cut together with it
        || (before.length + part.length <= MAX_WORDS && [...before, ...part].join(' ').length <= MAX_CHARS))) before.push(...part);
    else out.push([...part]);
  }
  return out.flatMap((p) => (p.length > MAX_WORDS || p.join(' ').length > MAX_CHARS ? cut(p) : [p.join(' ')]));
}

/** Pasted words -> {cues, left}: `left` is what looked like a heading or chords and was left out. */
export function fromWords(text, { split = true } = {}) {
  const cues = []; const left = [];
  let gap = false;
  for (const raw of String(text).replace(/^\uFEFF/, '').split(/\r\n|\r|\n/)) {
    const clean = raw.replace(/[\u0000-\u001f\u200b]/g, ' ').trim();
    if (!clean) { gap = cues.length > 0; continue; }
    if (split && isHeading(clean)) { left.push(clean); continue; }
    for (const part of split ? phrases(clean) : [clean]) {
      cues.push(line(part, null, null, gap ? { para: true } : {}));
      gap = false;
    }
  }
  return { cues, left };
}

/** Every phrase on its own line, an empty line where a verse ends: what lyrics.txt holds. */
export const toWords = (cues) => cues.filter((c) => c.text.trim())
  .map((c, i) => (c.para && i ? '\n' : '') + words(c.text).join(' ')).join('\n');

const share = (start, end, texts) => {
  const count = texts.map((t) => Math.max(1, words(t).length));
  const total = count.reduce((a, b) => a + b, 0);
  let sum = 0;
  return count.map((n, i) => {
    const from = Math.round(start + ((end - start) * sum) / total); sum += n;
    return [from, i === count.length - 1 ? end : Math.round(start + ((end - start) * sum) / total) - 1];
  });
};
const isTimed = (c) => c.start !== null;
const put = (cues, i, change) => cues.map((c, k) => (k === i ? { ...c, ...change } : c));
const estimate = (c) => Math.min(4000, Math.max(1000, words(c.text).length * 350));

/** Long lines (a draft made by the computer has whole sentences) as short phrases. */
export function shorten(cues, heard = []) {
  return cues.flatMap((c) => {
    const parts = phrases(c.text);
    if (parts.length < 2) return [c];
    const times = isTimed(c) && c.end !== null ? share(c.start, c.end, parts) : null;
    let said = 0;
    if (times) parts.forEach((part, k) => {
      const at = k ? sungAt(c, said, heard) : null; said += words(part).length;
      if (at !== null && at > times[k - 1][0] + SHORTEST && at < times[k][1] - 1) { times[k][0] = at; times[k - 1][1] = at - 1; }
    });
    return parts.map((text, i) => line(text, times ? times[i][0] : i ? null : c.start, times ? times[i][1] : null,
      !i && c.para ? { para: true } : {}));
  });
}

// ── where a word is sung ─────────────────────────────────────────────────
const bare = (w) => w.toLowerCase().normalize('NFD').replace(/[^\p{L}\p{N}]/gu, '');
/** When word `k` of a timed line is sung, from what the computer heard: `heard` is
 *  [{start, end, text}] in milliseconds of the show. A word somebody corrected takes the time of the
 *  one it replaced; one that was never heard is placed between its neighbours. null: not known. */
export function sungAt(c, k, heard) {
  if (!isTimed(c) || !heard?.length) return null;
  const mine = words(c.text); const end = c.end ?? c.start + HOLD;
  // A line may have been moved a little by hand, so look around it, and let the words decide.
  const near = heard.filter((w) => w.end > c.start - 700 && w.start < end + 700);
  if (!near.length || k < 1 || k >= mine.length) return null;
  // The longest run of words both have, in order. Close in time breaks ties: a refrain says the
  // same word again and again.
  const n = mine.length; const m = near.length;
  const inside = (w) => (w.start >= c.start - 150 && w.start < end ? 0.1 : 0);
  const score = Array.from({ length: n + 1 }, () => new Float64Array(m + 1));
  for (let a = n - 1; a >= 0; a -= 1) {
    for (let b = m - 1; b >= 0; b -= 1) {
      const same = bare(mine[a]) && bare(mine[a]) === bare(near[b].text);
      score[a][b] = Math.max(score[a + 1][b], score[a][b + 1], same ? score[a + 1][b + 1] + 1 + inside(near[b]) : 0);
    }
  }
  const pairs = [];
  for (let a = 0, b = 0; a < n && b < m;) {
    const same = bare(mine[a]) && bare(mine[a]) === bare(near[b].text);
    if (same && score[a][b] === score[a + 1][b + 1] + 1 + inside(near[b])) { pairs.push([a, b]); a += 1; b += 1; }
    else if (score[a][b] === score[a + 1][b]) a += 1; else b += 1;
  }
  const hit = pairs.find(([a]) => a === k);
  let at;
  if (hit) at = near[hit[1]].start;
  else {
    const p = pairs.findLast(([a]) => a < k); const q = pairs.find(([a]) => a > k);
    const between = near.slice(p ? p[1] + 1 : 0, q ? q[1] : m).filter((w) => w.start >= c.start - 150 && w.start < end);
    const from = p ? p[0] + 1 : 0; const to = q ? q[0] : n;
    if (between.length) at = between[Math.min(between.length - 1, Math.round(((k - from) * between.length) / (to - from)))].start;
    else if (p && q) at = near[p[1]].end + ((near[q[1]].start - near[p[1]].end) * (k - from)) / (to - from);
    else return null;
  }
  return at > c.start + SHORTEST && at < end - SHORTEST ? Math.round(at) : null;
}

/** Cut line `i` at the cursor. The second half starts when its first word is sung, where that is
 *  known, and by its share of the words where it is not. */
export function splitAt(cues, i, at, heard = []) {
  const c = cues[i]; const a = c.text.slice(0, at).trim(); const b = c.text.slice(at).trim();
  if (!a || !b) return cues;
  const sung = sungAt(c, words(a).length, heard);
  const times = sung !== null && c.end !== null ? [[c.start, sung - 1], [sung, c.end]] : isTimed(c) && c.end !== null ? share(c.start, c.end, [a, b]) : [[c.start, c.end], [null, null]];
  return [...cues.slice(0, i), { ...c, text: a, start: times[0][0], end: times[0][1] }, line(b, ...times[1]), ...cues.slice(i + 1)];
}
/** Where "Split" cuts when nobody put a cursor in the text: the middle word, not after a weak one. */
export function middle(text) {
  const spots = [...text.matchAll(/\s+/g)].map((m) => m.index);
  const cost = (at) => Math.abs(at - text.length / 2) + (WEAK.has(words(text.slice(0, at)).at(-1)?.toLowerCase()) ? 6 : 0);
  return spots.sort((a, b) => cost(a) - cost(b))[0] ?? 0;
}
export function joinNext(cues, i) {
  const a = cues[i]; const b = cues[i + 1];
  if (!b) return cues;
  const end = isTimed(a) ? (isTimed(b) ? b.end : a.end) : b.end;
  return [...cues.slice(0, i), { ...a, text: `${a.text.trim()} ${b.text.trim()}`.trim(), start: a.start ?? b.start, end }, ...cues.slice(i + 2)];
}
export const remove = (cues, i) => cues.filter((_, k) => k !== i);
export function insertAfter(cues, i) {
  const a = cues[i]; const b = cues[i + 1];
  const put2 = (first, fresh) => [...cues.slice(0, i), first, fresh, ...cues.slice(i + 1)];
  if (!a) return [line(''), ...cues];
  if (!b || !isTimed(b) || !isTimed(a) || a.end === null) return put2(a, line(''));
  if (b.start - a.end >= 400) return put2(a, line('', a.end + 1, Math.min(b.start - 1, a.end + 1500)));
  const half = Math.round((a.start + a.end) / 2);
  return put2({ ...a, end: half - 1 }, line('', half, a.end));
}

// ── tapping ──────────────────────────────────────────────────────────────
const before = (cues, i) => { for (let k = i - 1; k >= 0; k -= 1) if (isTimed(cues[k])) return k; return -1; };
const after = (cues, i) => { for (let k = i + 1; k < cues.length; k += 1) if (isTimed(cues[k])) return k; return -1; };

/** Line `i` starts at `at`. The line before ends here if it was still up or reached this far. */
export function tap(cues, i, at) {
  const p = before(cues, i);
  const t = Math.max(0, Math.round(at), p >= 0 ? cues[p].start + SHORTEST : 0);
  const old = cues[i];
  return cues.map((c, k) => {
    if (k === p) {
      if (c.end === null) return { ...c, end: t - c.start > HOLD ? c.start + Math.max(4000, estimate(c)) : t - 1 };
      const met = isTimed(old) && c.end >= old.start - JOINED;
      return met || c.end >= t ? { ...c, end: t - 1 } : c;
    }
    if (k === i) return { ...c, start: t, end: null, ...(c.end !== null && isTimed(c) ? { was: c.end - c.start } : {}) };
    // Tapped again and now later than what follows: those are due again too.
    if (k > i && isTimed(c) && c.start < t + SHORTEST) return { ...c, start: null, end: null };
    return c;
  });
}
/** Line `i` is over at `at`: a pause follows. */
export function release(cues, i, at) {
  if (!cues[i] || !isTimed(cues[i])) return cues;
  const n = after(cues, i);
  const end = Math.max(cues[i].start + SHORTEST, Math.round(at));
  return put(cues, i, { end: n >= 0 ? Math.min(end, Math.max(cues[i].start + 1, cues[n].start - 1)) : end });
}
/** Lines that were started and never ended get an end. */
export function closed(cues) {
  return cues.map((c, i) => {
    if (!isTimed(c)) return c;
    const { was, ...rest } = c;
    if (c.end !== null) return rest;
    const n = after(cues, i);
    const end = c.start + (was || estimate(c));
    return { ...rest, end: n >= 0 ? Math.max(c.start + 1, Math.min(end, cues[n].start - 1)) : end };
  });
}
/** The line to tap next when the sound is at `at`. */
export function dueAt(cues, at) {
  const i = cues.findIndex((c) => !isTimed(c) || c.start >= at);
  return i < 0 ? cues.length : i;
}

// ── moving ───────────────────────────────────────────────────────────────
// Where it is now is always allowed: a line that is already too short does not jump.
const clamp = (x, low, high, now) => Math.min(Math.max(x, Math.min(low, now)), Math.max(high, now));
const meets = (a, b) => a.end !== null && a.end >= b.start - JOINED;

/** Drag one edge. Where two lines touch, both follow. */
export function setEdge(cues, i, edge, at) {
  const c = cues[i];
  if (!c || !isTimed(c)) return cues;
  const t = Math.round(at);
  if (edge === 'start') {
    const p = before(cues, i); const a = cues[p];
    const both = p >= 0 && meets(a, c);
    const low = p < 0 ? 0 : both ? a.start + SHORTEST + 1 : (a.end ?? a.start) + 1;
    const start = clamp(t, low, (c.end ?? Infinity) - SHORTEST, c.start);
    const out = put(cues, i, { start });
    return both ? put(out, p, { end: start - 1 }) : out;
  }
  const n = after(cues, i); const b = cues[n];
  const both = n >= 0 && meets(c, b);
  const high = n < 0 ? Infinity : both ? (b.end ?? Infinity) - SHORTEST - 1 : b.start - 1;
  const end = clamp(t, c.start + SHORTEST, high, c.end ?? c.start + SHORTEST);
  const out = put(cues, i, { end });
  return both ? put(out, n, { start: end + 1 }) : out;
}
/** Move a whole line; it keeps its length, and lines that touch it stretch to follow. */
export function moveLine(cues, i, start) {
  const c = cues[i];
  if (!c || !isTimed(c)) return cues;
  const p = before(cues, i); const n = after(cues, i); const a = cues[p]; const b = cues[n];
  const length = (c.end ?? c.start + SHORTEST) - c.start;
  const withA = p >= 0 && meets(a, c); const withB = n >= 0 && meets(c, b);
  const low = p < 0 ? 0 : withA ? a.start + SHORTEST + 1 : (a.end ?? a.start) + 1;
  const high = n < 0 ? Infinity : (withB ? (b.end ?? Infinity) - SHORTEST : b.start) - 1 - length;
  const t = clamp(Math.round(start), low, high, c.start);
  let out = put(cues, i, { start: t, end: c.end === null ? null : t + length });
  if (withA) out = put(out, p, { end: t - 1 });
  if (withB) out = put(out, n, { start: t + length + 1 });
  return out;
}
/** A line that gives way to the one being moved stays up at least this long, and one shorter
 *  than this has been squeezed. */
const BRIEF = 600;
/** A line touching the one being moved follows it while it is no longer on screen than this. */
const FOLLOWS = 4000;
/** Take the whole of line `i` to start at `start`, as far as its neighbours allow. Unlike a drag
 *  on the picture it can go a long way: a line it was touching does not stay up all the way, and
 *  a squeezed line gets the time it takes to read. `cues` itself when nothing can move. */
export function moveTo(cues, i, start) {
  const c = cues[i];
  if (!c || !isTimed(c)) return cues;
  const p = before(cues, i); const n = after(cues, i); const a = cues[p]; const b = cues[n];
  const withA = p >= 0 && meets(a, c); const withB = n >= 0 && meets(c, b);
  const keeps = (x) => Math.min((x.end ?? x.start + SHORTEST) - x.start, BRIEF);
  const had = c.end === null ? estimate(c) : c.end - c.start;
  const wanted = had < BRIEF ? estimate(c) : had;
  const low = p < 0 ? 0 : withA ? a.start + keeps(a) + 1 : (a.end ?? a.start) + 1;
  const last = n < 0 ? Infinity : withB ? (b.end ?? b.start + estimate(b)) - keeps(b) - 1 : b.start - 1;
  const t = clamp(Math.round(start), low, last - wanted >= low ? last - wanted : last - had, c.start);
  const length = Math.min(wanted, Math.max(had, last - t));
  if (t === c.start && length === had) return cues;
  let out = put(cues, i, { start: t, end: c.end === null ? null : t + length });
  if (withA && (t <= a.end || t - 1 - a.start <= FOLLOWS)) out = put(out, p, { end: t - 1 });
  const next = t + length + 1;
  if (withB && (next > b.start || (b.end ?? b.start) - next <= FOLLOWS)) out = put(out, n, { start: next });
  return out;
}
/** A little earlier or later: the whole line. */
export const slide = (cues, i, by) => (cues[i] && isTimed(cues[i]) ? moveTo(cues, i, cues[i].start + by) : cues);
/** A new start for line `i`: its edge, or the whole line when that is past where it ends. */
export function setStart(cues, i, at) {
  const c = cues[i];
  return c && c.end !== null && at > c.end - SHORTEST ? moveTo(cues, i, at) : setEdge(cues, i, 'start', at);
}
/** Stretches with no words at least this long are worth showing. */
const SILENCE = 3000;
/** How long nothing is on screen after line `i`, or 0 when the next one follows soon. */
export function silenceAfter(cues, i) {
  const c = cues[i]; const n = after(cues, i);
  if (!c || !isTimed(c) || c.end === null || n < 0) return 0;
  const gap = cues[n].start - c.end;
  return gap >= SILENCE ? gap : 0;
}
/** Move line `from` and everything after it. All of them is `from` 0. */
export function shiftFrom(cues, from, by) {
  const first = cues.findIndex((c, k) => k >= from && isTimed(c));
  if (first < 0) return cues;
  const p = before(cues, first); const a = cues[p];
  const touch = p >= 0 && meets(a, cues[first]);
  const low = p < 0 ? 0 : touch ? a.start + SHORTEST + 1 : (a.end ?? a.start) + 1;
  const move = Math.max(Math.round(by), Math.min(0, low - cues[first].start));
  return cues.map((c, k) => {
    if (k >= first && isTimed(c)) return { ...c, start: c.start + move, end: c.end === null ? null : c.end + move };
    return touch && k === p ? { ...c, end: cues[first].start + move - 1 } : c;
  });
}

// ── saving ───────────────────────────────────────────────────────────────
/** Lines with words but no time that have a timed line after them. */
export function holes(cues) {
  const last = cues.findLastIndex(isTimed);
  return cues.flatMap((c, i) => (i < last && !isTimed(c) && c.text.trim() ? [i] : []));
}
/** Give the holes the room there is between the lines around them. */
export function fillHoles(cues) {
  let list = closed(cues.filter((c) => c.text.trim() || isTimed(c)));
  for (let i = 0; i < list.length; i += 1) {
    if (isTimed(list[i])) continue;
    const n = after(list, i);
    if (n < 0) break;
    const need = list.slice(i, n).reduce((sum, c) => sum + estimate(c), 0);
    let from = i; let start; let end = list[n].start - 1;
    if (i === 0) start = Math.max(0, end - need);
    else if (end - list[i - 1].end >= 300 * (n - i)) { start = list[i - 1].end + 1; end = Math.min(end, start + need); }
    else { from = i - 1; start = list[from].start; }
    const short = start + 200 * (n - from) - end;
    if (short > 0) { list = shiftFrom(list, n, short); end += short; }     // no room at all: the rest moves on
    share(start, end, list.slice(from, n).map((c) => c.text)).forEach(([s, e], k) => {
      list[from + k] = { ...list[from + k], start: s, end: e };
    });
    i = n;
  }
  return list;
}
export const toServer = (cues) => closed(cues).filter((c) => isTimed(c) && c.text.trim())
  .map((c) => ({ start: c.start / 1000, end: c.end / 1000, text: c.text }));
export const waiting = (cues) => cues.filter((c) => !isTimed(c) && c.text.trim()).length;
/** The same work? Ids and layout do not count. */
export const print = (cues) => JSON.stringify(closed(cues).filter((c) => c.text.trim() || isTimed(c)).map((c) => [c.start, c.end, c.text.trim()]));

// ── the clocks ───────────────────────────────────────────────────────────
/** From pairs of [second in the sound, second in the show]. One pair is a plain shift. */
export function clockMap(pairs) {
  const go = (x, a, b) => {
    if (pairs.length < 2) return x - pairs[0][a] + pairs[0][b];
    let i = pairs.findIndex((p) => p[a] > x);
    if (i < 0) i = pairs.length - 1;
    const p = pairs[Math.max(0, i - 1)]; const q = pairs[Math.max(1, i)];
    return p[b] + ((x - p[a]) * (q[b] - p[b])) / (q[a] - p[a]);
  };
  return { toShow: (t) => go(t, 0, 1), toMedia: (t) => go(t, 1, 0) };
}

// ── how it is written and drawn ──────────────────────────────────────────
export function stamp(ms, digits = 2) {
  if (ms === null || ms === undefined) return '';
  const unit = 10 ** (3 - digits); const all = Math.round(ms / unit);
  const per = 10 ** digits; const s = Math.floor(all / per);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}${digits ? `.${String(all % per).padStart(digits, '0')}` : ''}`;
}
/** "1:02.35", "62,35" or "62" -> milliseconds, or null when it is not a time. */
export function readStamp(text) {
  const m = /^\s*(?:(\d{1,3}):)?(\d{1,4})(?:[.,](\d{1,3}))?\s*$/.exec(text);
  if (!m || (m[1] !== undefined && Number(m[2]) > 59)) return null;
  return (Number(m[1] || 0) * 60 + Number(m[2])) * 1000 + Number((m[3] || '').padEnd(3, '0'));
}

/** Break a text as the video does (libass, WrapStyle 0): fill each line, then even out pairs. */
export function wrap(text, measure, most) {
  return String(text).split('\n').flatMap((row) => {
    const list = words(row);
    if (!list.length) return [''];
    const lines = [[]];
    for (const word of list) {
      const here = lines.at(-1);
      if (here.length && measure([...here, word].join(' ')) > most) lines.push([word]); else here.push(word);
    }
    for (let moved = true; moved;) {
      moved = false;
      for (let i = 0; i + 1 < lines.length; i += 1) {
        const a = lines[i]; const b = lines[i + 1];
        if (a.length < 2) continue;
        const width = (w) => measure(w.join(' '));
        const shorter = a.slice(0, -1); const longer = [a.at(-1), ...b];
        if (width(longer) <= most && Math.abs(width(shorter) - width(longer)) < Math.abs(width(a) - width(b))) {
          lines[i] = shorter; lines[i + 1] = longer; moved = true;
        }
      }
    }
    return lines.map((l) => l.join(' '));
  });
}

// ── undo ─────────────────────────────────────────────────────────────────
/** Keeps earlier lists. Changes with the same `key` in a row (one drag, one word) are one step. */
export function undoable(first) {
  let past = []; let future = []; let now = first; let key = null;
  return {
    get now() { return now; },
    get canUndo() { return past.length > 0; },
    get canRedo() { return future.length > 0; },
    set(next, what = null) {
      if (next === now) return false;
      if (what === null || what !== key) past = [...past.slice(-199), now];
      key = what; future = []; now = next;
      return true;
    },
    settle() { key = null; },
    undo() { if (!past.length) return false; future.push(now); now = past.pop(); key = null; return true; },
    redo() { if (!future.length) return false; past.push(now); now = future.pop(); key = null; return true; },
  };
}

/** How far line `i` may go when it is dragged: {min, max} in milliseconds. */
export function limits(cues, i) {
  const c = cues[i]; const p = before(cues, i); const n = after(cues, i); const a = cues[p]; const b = cues[n];
  return {
    min: Math.min(c.start, p < 0 ? 0 : meets(a, c) ? a.start + SHORTEST + 1 : (a.end ?? a.start) + 1),
    max: n < 0 ? null : Math.max(c.end ?? c.start, meets(c, b) ? (b.end ?? Infinity) - SHORTEST - 1 : b.start - 1),
  };
}
