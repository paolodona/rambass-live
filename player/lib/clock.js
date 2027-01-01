// The screens follow the sound. Ten times a second they hear where the song is; between two
// messages, or when none comes, they go on by themselves. Pure.

/** `{hear(at, now, running), at(now)}`: seconds of the song, `now` in ms of this window's clock. */
export function follower() {
  let base = null; let running = false; let still = 0; let recent = [];
  return {
    hear(at, now, runs = true) {
      running = runs;
      if (!runs) { still = at; base = null; recent = []; return; }
      // A message is never early, only late: the largest of the last few is the truest.
      const offset = at - now / 1000;
      if (recent.length && Math.abs(offset - base) > 0.25) recent = [];     // a jump: another song
      recent.push(offset); if (recent.length > 15) recent.shift();
      const best = Math.max(...recent);
      base = base === null || Math.abs(best - base) > 0.25 ? best : base + (best - base) * 0.3;
    },
    at: (now) => (running && base !== null ? base + now / 1000 : still),
    get running() { return running; },
  };
}

/** Where the song is musically: `{section, next, bars, beat, beats, fresh}`. `bars` is how many are
 *  left until the next section, this one included. */
export function whereIs(song, t) {
  const i = song.sections.findLastIndex((s) => s.at <= t + 0.02);
  const next = song.sections[i + 1] || null;
  const { beats } = song; let lo = 0; let hi = beats.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (beats[m][0] <= t) lo = m + 1; else hi = m; }
  const now = beats[lo - 1] || null; const after = beats[lo];
  const until = next ? next.at : song.length ?? Infinity;
  return {
    section: song.sections[i]?.name || '', next: next?.name || '',
    bars: now && Number.isFinite(until) ? Math.max(0, Math.ceil((until - t) / song.bar_seconds - 0.02)) : 0,
    beat: now ? now[2] : 0, beats: now ? beats.filter((b) => b[1] === now[1]).length : 0,
    fresh: now ? Math.max(0, 1 - (t - now[0]) / ((after?.[0] ?? now[0] + 0.5) - now[0])) : 0,
  };
}

/** The sound the pedal has to be on at `t`, or null. */
export const soundAt = (song, t) => song.pedal.findLast((p) => p.at <= t) || song.pedal[0] || null;
/** How early a change is sent: a pedal takes a moment, and early is not heard. */
export const PEDAL_LEAD = 0.12;
/** One Program Change and never Bank Select (CC 0, CC 32): after that pair the pedal stopped
 *  answering until its power was pulled. A show made before this may name a bank: send nothing,
 *  because the program alone would pick another memory. */
export const pedalBytes = (p, channel) => (p.bank ? [] : [[0xc0 | (channel - 1), p.program]]);
