// The whole set: how many pieces are left, what anybody could do now, and every song in order.
import { h, fill, keepFocus } from '../lib/dom.js';
import { mark, button } from '../lib/ui.js';
import { shown, STATES, STACK, SHORT, PIECES, setSummary, rowLine, todoFilters, filterTodo, plural, person } from '../lib/state.js';
import { api } from '../api.js';
import { songHref } from '../lib/route.js';

const FEW = 5;
let filter = '';
let all = false;

export async function setScreen(root, route, app) {
  let set = await api('/set');
  const top = h('div', { class: 'hero' });
  const todo = h('section', { class: 'todo', 'aria-labelledby': 'todo-title' });
  const order = h('section', { class: 'order', 'aria-labelledby': 'order-title' });
  fill(root, top, h('div', { class: 'set' }, todo, order));

  function drawTop() {
    const s = setSummary(set);
    const lines = [`${s.approved} of ${plural(s.total, 'piece')} approved.`, `${s.songsDone} of ${plural(s.songs, 'song')} finished.`,
      s.unreadable > 0 && `${plural(s.unreadable, 'song')} cannot be read and ${s.unreadable === 1 ? 'is' : 'are'} not counted.`,
      s.toCheck > 0 && `${s.toCheck} only ${s.toCheck === 1 ? 'needs' : 'need'} somebody to check ${s.toCheck === 1 ? 'it' : 'them'}.`].filter(Boolean);
    fill(top,
      h('h1', { tabindex: -1 }, s.total === 0 ? 'No songs in the set yet' : s.left ? `${plural(s.left, 'piece')} left until the set is ready` : s.unreadable ? 'Some songs cannot be read' : 'The set is ready'),
      s.total > 0 && h('p', { class: 'lead' }, lines.join(' ')),
      s.total > 0 && desk(set.order),
      s.total > 0 && h('ul', { class: 'legend' }, STACK.map((k) => h('li', { class: `s-${k}` }, h('span', { class: 'cell', 'aria-hidden': 'true' }),
        `${STATES[k].word}: ${s.counts[k]}`))));
  }

  function drawTodo() {
    const items = set.todo || [];
    const filters = todoFilters(items);
    if (!filters.some((f) => f.name === filter)) filter = '';
    const found = filterTodo(items, filter);
    const visible = all ? found : found.slice(0, FEW);
    const chip = (name, label) => h('button', { type: 'button', class: 'chip', 'aria-pressed': String(filter === name), 'data-focus': `chip-${name}`,
      onclick: () => { filter = name; all = false; drawTodo(); } }, label);
    keepFocus(todo, () => fill(todo, h('h2', { id: 'todo-title' }, 'You could do this now'),
      !items.length && h('p', {}, setSummary(set).left ? 'Nothing is waiting for you right now. Open a song to see what it still needs.' : 'Nothing. Go and play.'),
      filters.length > 1 && h('div', { class: 'chips', role: 'group', 'aria-label': 'Show only' }, chip('', `All ${items.length}`),
        filters.map((f) => chip(f.name, `${f.name} ${f.count}`))),
      h('ul', { class: 'plain-list' }, visible.map((t) => h('li', {},
        h('a', { class: 'job', href: songHref(t.ref, t.piece) },
          h('strong', {}, `${SHORT[t.piece] || t.piece} for ${t.title}`), h('span', {}, t.next_action))))),
      found.length > FEW && button(all ? 'Show fewer' : `Show all ${found.length}`, { 'data-focus': 'todo-more', 'aria-expanded': String(all),
        onclick: () => { all = !all; drawTodo(); } })));
  }

  function row(song, number) {
    const by = new Map((song.pieces || []).map((p) => [p.key, p]));
    const keys = [...PIECES, ...[...by.keys()].filter((k) => !PIECES.includes(k))];
    const claims = (song.pieces || []).filter((p) => p.claimed_by && shown(p) !== 'approved')
      .map((p) => `${person(p.claimed_by)} is on ${(SHORT[p.key] || p.key).toLowerCase()}`);
    const done = song.total > 0 && song.approved >= song.total;
    return h('li', {}, h('a', { class: `row${done ? ' done' : ''}`, href: songHref(song.ref), 'data-focus': `row-${song.ref}` },
      h('span', { class: 'row-no' }, number || ''),
      h('span', { class: 'row-name' }, h('span', { class: 'row-title' }, song.title),
        h('span', { class: 'quiet' }, [rowLine(song), ...claims].join('. '))),
      song.total > 0 && h('span', { class: 'pieces' }, keys.map((k) => {
        const p = by.get(k);
        return p ? h('span', { class: `piece s-${shown(p)}`, title: `${SHORT[k] || k}: ${STATES[shown(p)].word}` }, mark(shown(p)),
          h('span', { class: 'piece-name' }, SHORT[k] || k), h('span', { class: 'sr' }, `: ${STATES[shown(p)].word}. `))
          : h('span', { class: 'piece none' });
      }))));
  }

  function drawOrder() {
    keepFocus(order, () => fill(order, h('h2', { id: 'order-title' }, 'Running order'),
      h('ol', { class: 'plain-list rows' }, (set.order || []).map((s) => row(s, s.position))),
      (set.excluded || []).length > 0 && h('details', { class: 'panel' }, h('summary', {}, `Left out of the set: ${set.excluded.length}`),
        h('ul', { class: 'plain-list rows' }, set.excluded.map((s) => row(s, ''))))));
  }

  const draw = () => { drawTop(); drawTodo(); drawOrder(); };
  draw();
  return { title: `${setSummary(set).left} pieces left`, async refresh() {
    set = await api('/set');
    if (app.current(route)) draw();
  } };
}

/** The whole set at a glance: one column a song, in order, done pieces filled from the bottom. */
function desk(songs) {
  return h('div', { class: 'desk', 'aria-hidden': 'true' }, songs.map((song) => {
    const states = (song.pieces || []).map(shown).sort((a, b) => STACK.indexOf(a) - STACK.indexOf(b));
    return h('a', { class: 'strip', href: songHref(song.ref), tabindex: -1, title: `${song.title}: ${rowLine(song)}` },
      h('span', { class: 'strip-no' }, song.position ?? ''), states.map((s) => h('span', { class: `cell s-${s}` })));
  }));
}
