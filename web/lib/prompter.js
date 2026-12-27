// How the teleprompter moves: pure sums, so the preview here and the player on stage scroll alike.
// Lines are {start, end} in seconds of the show, in order.

/** How long the text takes to glide up by one line. */
export const GLIDE = 0.6;
/** A silence of this many bars or more is counted down. */
export const LONG = 2;

const smooth = (x) => { const t = Math.min(1, Math.max(0, x)); return t * t * (3 - 2 * t); };

/** When line `i` has passed and the next takes its place at the top: as soon as it is sung, and
 *  never so late that the next one starts before it is there. */
export function passed(lines, i) {
  const next = lines[i + 1];
  return next ? Math.min(lines[i].end, Math.max(lines[i].start, next.start - GLIDE / 2)) : Infinity;
}

/** How many lines have gone up by `t`: 3.5 is halfway between the fourth and the fifth. */
export function scrolled(lines, t) {
  let up = 0;
  for (let i = 0; i < lines.length - 1; i += 1) {
    const at = passed(lines, i);
    if (t <= at) break;
    up += smooth((t - at) / GLIDE);
  }
  return up;
}

/** The line that is being sung, or -1. */
export const sung = (lines, t) => lines.findIndex((l) => l.start <= t && t < l.end);

/** Whole bars until the singing starts, when that is long enough to need counting; else 0. */
export function barsToWait(lines, t, bar) {
  const i = lines.findIndex((l) => l.start > t);
  if (i < 0 || !(bar > 0) || sung(lines, t) >= 0) return 0;
  const from = i ? lines[i - 1].end : 0;
  return lines[i].start - from >= LONG * bar ? Math.ceil((lines[i].start - t) / bar - 1e-6) : 0;
}

/** What the screen counts at `t`, a moment of the show: `{bar, bars, beat, beats, fresh}`, or null
 *  outside the count-in. `clicks` are the count-in's own beats, `[seconds, bar, beat]`, so the
 *  picture and the sound count the same thing. `fresh` runs from 1 on the beat to 0 at the next. */
export function countIn(clicks, end, t) {
  if (!clicks.length || t < clicks[0][0] || t >= end) return null;
  const i = clicks.findLastIndex((c) => c[0] <= t);
  const [at, bar, beat] = clicks[i];
  return { bar, bars: clicks.at(-1)[1], beat, beats: clicks.filter((c) => c[1] === bar).length, last: bar === clicks.at(-1)[1],
    fresh: 1 - (t - at) / ((clicks[i + 1]?.[0] ?? end) - at) };
}
