// Where the show is, and what a press does. Pure: the same answers in a test as on stage.
//
// waiting: silent, the next song on the screens.   playing: a song runs.
// stopping: somebody stopped it and it fades.      over: the last song has ended.

/** After a song starts or ends, a press is ignored this long: a foot that comes down twice. */
export const GUARD_MS = 500;

export const start = (songs, index = 0) => ({ songs, index: Math.min(Math.max(0, index), Math.max(0, songs.length - 1)), phase: 'waiting', since: -Infinity });

/** `{state, act}`: `act` is what the sound has to do: 'play', 'stop', 'select', 'finish' or null. */
export function press(state, what, now, n = 0) {
  const { songs, index, phase, since } = state;
  const same = { state, act: null };
  if (!songs.length) return same;
  const at = (i, more = {}) => ({ state: { ...state, index: i, phase: 'waiting', since: now, ...more }, act: 'select' });
  switch (what) {
    case 'go':
      if (now - since < GUARD_MS) return same;
      if (phase === 'waiting') return { state: { ...state, phase: 'playing', since: now }, act: 'play' };
      // A song without sound (sung, or its backing track is missing) ends when the band says so.
      if (phase === 'playing' && songs[index].silent) return { ...ended(state, now), act: 'select' };
      return same;                               // a stray foot cannot stop a song
    case 'stop':
      if (phase !== 'playing') return same;
      if (songs[index].silent) return at(index);
      return { state: { ...state, phase: 'stopping', since: now }, act: 'stop' };
    case 'back': return phase === 'over' ? at(songs.length - 1) : phase === 'waiting' && index > 0 ? at(index - 1) : same;
    case 'next': return phase === 'waiting' && index < songs.length - 1 ? at(index + 1) : same;
    case 'choose': return (phase === 'waiting' || phase === 'over') && songs[n] ? at(n) : same;
    default: return same;
  }
}

/** The song has come to its end, or has faded out after a stop. */
export function ended(state, now) {
  const { songs, index, phase } = state;
  if (phase === 'stopping') return { state: { ...state, phase: 'waiting', since: now } };
  if (phase !== 'playing') return { state };
  if (index === songs.length - 1) return { state: { ...state, phase: 'over', since: now } };
  const next = { ...state, index: index + 1, since: now };
  // The sound has already gone into the next one by itself.
  return { state: songs[index].run_on && !songs[index + 1].silent && !songs[index].silent ? { ...next, phase: 'playing' } : { ...next, phase: 'waiting' } };
}

// ── after a crash or a power cut ─────────────────────────────────────────
/** Longer than this and the band has stopped: wait at that song instead of coming in by surprise. */
export const RESUME_MS = 45_000;

/** What to do with the state that was saved: `{index, at}`; `at` null means wait, else go on there.
 *  `saved`: {index, phase, at, wall}, `at` in seconds of the song when the wall clock said `wall`. */
export function resume(saved, songs, wall) {
  const index = Math.min(Math.max(0, saved?.index | 0), Math.max(0, songs.length - 1));
  const gone = wall - (saved?.wall ?? 0);
  if (saved?.phase !== 'playing' || typeof saved.at !== 'number' || gone < 0 || gone > RESUME_MS || songs[index]?.silent) return { index, at: null };
  return { index, at: saved.at + gone / 1000 };
}
