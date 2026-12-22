// The running order to read from across a room, with whether each song can be played yet.
import { h, fill } from '../lib/dom.js';
import { api } from '../api.js';
import { mark } from '../lib/ui.js';
import { songHref } from '../lib/route.js';
import { plural } from '../lib/state.js';

export async function showScreen(root, route, app) {
  let set = await api('/set');
  const draw = () => {
    const songs = (set.order || []).filter((s) => s.position);
    const timed = songs.filter((s) => Number(s.minutes) > 0);
    const minutes = timed.reduce((sum, s) => sum + Number(s.minutes), 0);
    const ready = songs.filter((s) => s.total > 0 && s.approved >= s.total).length;
    fill(root, h('div', { class: 'hero' }, h('h1', { tabindex: -1 }, set.title || 'Running order'),
      h('p', { class: 'lead' }, `${ready} of ${plural(songs.length, 'song')} ready.`
        + (timed.length ? ` ${timed.length === songs.length ? 'About' : `At least`} ${Math.round(minutes)} minutes of music${timed.length < songs.length ? `, with ${plural(songs.length - timed.length, 'song')} not measured yet` : ''}.` : ''))),
    h('ol', { class: 'plain-list big-order' }, songs.map((s) => {
      const done = s.total > 0 && s.approved >= s.total;
      return h('li', {}, h('a', { href: songHref(s.ref), class: `s-${done ? 'approved' : 'missing'}` }, h('span', { class: 'row-no' }, s.position ?? ''),
        h('span', { class: 'row-title' }, s.title), h('span', { class: 'big-state' }, mark(done ? 'approved' : 'missing'), done ? 'Ready' : s.problem ? 'Cannot be read' : `${s.total - s.approved} left`)));
    })));
  };
  draw();
  return { title: 'Show', async refresh() { set = await api('/set'); if (app.current(route)) draw(); } };
}
