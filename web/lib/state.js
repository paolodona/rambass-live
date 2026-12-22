// Words, marks and counting for the pieces of a song. Pure: no DOM, no fetch.

export const PIECES = ['facts', 'drums', 'backing', 'count_in', 'lyrics', 'video', 'pedal', 'rehearsed'];

export const SHORT = {
  facts: 'Facts', drums: 'Drums', backing: 'Backing', count_in: 'Count-in',
  lyrics: 'Lyrics', video: 'Video', pedal: 'Pedal', rehearsed: 'Rehearsed',
};

// Each state has a word AND a mark of its own shape: colour only repeats what they say.
export const STATES = {
  approved: { word: 'Approved', mark: 'tick' },
  needs_listen: { word: 'Ready to check', mark: 'play' },
  check_again: { word: 'Changed, check again', mark: 'again' },
  in_progress: { word: 'Started', mark: 'half' },
  missing: { word: 'Not started', mark: 'ring' },
};
export const STACK = ['approved', 'needs_listen', 'check_again', 'in_progress', 'missing'];

export function shown(piece) {
  if (piece.check_again && piece.state !== 'approved') return 'check_again';
  return STATES[piece.state] ? piece.state : 'missing';
}

export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const list = (value) => (value === undefined || value === null || value === '' ? []
  : Array.isArray(value) ? value : [value]);

export function setSummary(set) {
  const order = set.order || [];
  const totals = set.totals || order.reduce((sum, s) => ({
    approved: sum.approved + s.approved, total: sum.total + s.total,
  }), { approved: 0, total: 0 });
  const counts = Object.fromEntries(STACK.map((k) => [k, 0]));
  for (const song of order) for (const p of song.pieces || []) counts[shown(p)] += 1;
  return {
    ...totals,
    left: Math.max(0, totals.total - totals.approved),
    songs: order.length,
    unreadable: order.filter((s) => s.problem).length,
    songsDone: order.filter((s) => s.total > 0 && s.approved >= s.total).length,
    counts,
    toCheck: counts.needs_listen + counts.check_again,
  };
}

/** The pieces that are ready for ears, then what was changed, in words. */
export function rowLine(song) {
  const left = Math.max(0, song.total - song.approved);
  if (song.problem) return song.problem;
  if (!song.total) return 'Nothing to do';
  if (!left) return 'Ready for the gig';
  const ready = (song.pieces || [])
    .filter((p) => ['needs_listen', 'check_again'].includes(shown(p))).length;
  return ready ? `${left} left, ${ready} ready to check` : `${left} left`;
}

export const SKILLS = {
  listen: 'Listening', facts: 'Song facts', drums: 'Drums', mix: 'Mixing', words: 'Words', video: 'Video',
  pedal: 'Pedal', band: 'Whole band',
};
export const skillName = (key) => SKILLS[key]
  || String(key || 'other').replace(/[_-]+/g, ' ').replace(/^./, (c) => c.toUpperCase());

/** Filters worth showing for a todo list: only those that have something behind them. */
export function todoFilters(todo) {
  const seen = new Map();
  for (const item of todo) {
    const name = skillName(item.skill || item.piece);
    seen.set(name, (seen.get(name) || 0) + 1);
  }
  return [...seen].map(([name, count]) => ({ name, count }));
}
export const filterTodo = (todo, name) =>
  (name ? todo.filter((t) => skillName(t.skill || t.piece) === name) : todo);

/** People arrive as a name, an address or {name, email}; an address shows only its first part. */
export function person(who) {
  if (!who) return '';
  if (typeof who === 'object') return person(who.name || who.email);
  return String(who).includes('@') ? String(who).split('@')[0] : String(who);
}
export function isMe(who, me) {
  if (!who || !me) return false;
  if (typeof who === 'object') return isMe(who.email || who.name, me);
  const text = String(who).toLowerCase();
  return [me.email, me.name].some((x) => x && x.toLowerCase() === text);
}

export function when(iso, now = Date.now()) {
  // SQLite hands back times without a zone; they are UTC.
  const text = String(iso || '');
  const at = Date.parse(/([zZ]|[+-]\d\d:?\d\d)$/.test(text) || !text.includes(':') ? text : `${text}Z`);
  if (Number.isNaN(at)) return '';
  const mins = Math.round((now - at) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${plural(mins, 'minute')} ago`;
  if (mins < 60 * 24) return `${plural(Math.round(mins / 60), 'hour')} ago`;
  if (mins < 60 * 24 * 7) return `${plural(Math.round(mins / 1440), 'day')} ago`;
  return new Date(at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
