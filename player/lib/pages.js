// The screens of the control window, and which of them each thing ready() says belongs to. Pure.

export const PAGES = [['songs', 'Set list'], ['show', 'Shows'], ['setup', 'Setup'], ['check', 'Gig check'], ['player', 'Player']];
const WHERE = { songs: 'songs', show: 'show', sound: 'setup', screens: 'setup', pedal: 'setup', computer: 'check', facts: 'check', programs: 'check' };
export const pageOf = (where) => WHERE[where];

/** Per screen, how many things stop the show there; or, with none, how many to look at. */
export function badges(list) {
  const out = {};
  for (const { level, where } of list) {
    const page = pageOf(where); const had = out[page];
    if (!had || (level === 'stop' && had.level !== 'stop')) out[page] = { level, n: 1 };
    else if (had.level === level) had.n += 1;
  }
  return out;
}

export const firstStop = (list) => PAGES.map(([id]) => id).find((id) => list.some((x) => x.level === 'stop' && pageOf(x.where) === id)) || null;
