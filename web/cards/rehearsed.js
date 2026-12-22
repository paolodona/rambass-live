// The band says when a song has been played through with everything on. What it needs for that
// is listed, so nobody turns up to a rehearsal without a backing track.
import { h, fill } from '../lib/dom.js';
import { stateTag } from '../lib/ui.js';
import { shown } from '../lib/state.js';
import { songHref } from '../lib/route.js';

const NEEDS = ['backing', 'count_in', 'lyrics', 'video', 'pedal'];

export function render(el, piece, song) {
  const parts = song.pieces.filter((p) => NEEDS.includes(p.key));
  if (piece.state === 'approved' || !parts.length) { el.replaceChildren(); return; }
  const missing = parts.filter((p) => ['missing', 'in_progress'].includes(p.state));
  fill(el, h('p', {}, missing.length ? 'You can rehearse it before everything is there. This is how far it is:'
    : 'Everything for a rehearsal is there.'),
  h('ul', { class: 'plain-list needs' }, parts.map((p) => h('li', {},
    h('a', { href: songHref(song.ref, p.key) }, p.title), stateTag(shown(p))))));
}

export function action(piece, song, ctx) {
  return piece.state === 'missing' ? { label: 'We have rehearsed it', run: () => ctx.approve(piece) } : null;
}
