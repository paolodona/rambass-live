// The two clocks (docs/hosted.md, "Clocks"). Lyric cues run on the show clock: 0 is the start
// of the count-in. The backing track starts AFTER the count-in, so on it a cue is due at
// cue - countIn. A recording of the album is on neither clock. Pure.

export function countInSeconds(facts) {
  const bpm = Number(facts && facts.bpm);
  const bars = Number(facts && facts.count_in_bars);
  const [num, den] = String((facts && facts.time_signature) || '4/4').split('/').map(Number);
  if (!(bpm > 0) || !(bars > 0) || !(num > 0) || !(den > 0)) return 0;
  // BPM counts quarter notes whatever the time signature is, as in Reaper.
  return bars * num * (60 / bpm) * (4 / den);
}

export function barToShow(bar, beat, facts) {
  const bpm = Number(facts && facts.bpm) || 0;
  const [num, den] = String((facts && facts.time_signature) || '4/4').split('/').map(Number);
  if (!(bpm > 0) || !(num > 0) || !(den > 0)) return null;
  const perBeat = (60 / bpm) * (4 / den);
  return countInSeconds(facts) + ((bar - 1) * num + (beat - 1)) * perBeat;
}

/** Musical bar -> the number on Reaper's ruler, which is the one people say out loud. */
export const rulerBar = (bar, facts) => Number(bar) + (Number(facts && facts.count_in_bars) || 0);

/** Which clock a file runs on: 'show', 'base' (bar 1 at 0) or 'recording'. */
export function clockOf(path, pieceKey = '') {
  const p = String(path);
  if (/^(source|stems)\//.test(p)) return 'recording';
  if (/^video\//.test(p)) return 'show';
  if (/^render\/(sticks|click)\b/.test(p)) return 'show';
  // The rendered drums start on bar 1, like the backing track.
  if (pieceKey === 'backing' || /^(render|practice)\//.test(p) || p === 'qa/candidate.wav') return 'base';
  return null;
}

/** Bar 1 of the recording in seconds, when somebody marked it on this device under Song facts. The
 *  stems are the recording taken apart, so they count too. `byEar` is the draft of those tools. */
export const markedBar1 = (byEar) => Object.entries(byEar?.barOne || {})
  .find(([path, at]) => /^(source|stems)\//.test(path) && typeof at === 'number')?.[1];

export function lyricClock(path) {
  // A draft was written down from the recording and nobody has moved it to the show yet.
  return /\.draft\.[a-z]+$/.test(String(path)) ? 'recording' : 'show';
}

/** Seconds to add to a player's time to get cue time, or null when the two do not line up. */
export function cueOffset(lyrics, media, facts) {
  if (!lyrics || !media) return null;
  if (lyrics === media) return 0;
  if (lyrics === 'show' && media === 'base') return countInSeconds(facts);
  if (lyrics === 'base' && media === 'show') return -countInSeconds(facts);
  return null;
}

export function clock(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
