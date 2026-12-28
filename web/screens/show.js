// Can we play the gig? What stops it, in running order, and the whole show in one zip for Reaper.
import { h, fill, keepFocus } from '../lib/dom.js';
import { api, API } from '../api.js';
import { mark } from '../lib/ui.js';
import { songHref } from '../lib/route.js';
import { SHORT, plural } from '../lib/state.js';

let chosen = '';  // which setlist, for as long as the site is open
let click = true;

export const lasts = (seconds) => `${Math.floor(Math.round(seconds) / 60)}:${String(Math.round(seconds) % 60).padStart(2, '0')}`;
export const weighs = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`);

/** What the screen says at the top. Pure. */
export function verdict(show) {
  const ready = show.songs.filter((s) => !s.stops.length && !s.problem).length;
  const unknown = show.songs.filter((s) => s.seconds === null).length;
  const minutes = Math.round(show.seconds / 60);
  return {
    ready,
    all: show.songs.length > 0 && ready === show.songs.length && !show.unknown.length,
    line: `${ready} of ${plural(show.songs.length, 'song')} can be played.`,
    length: show.songs.length ? `${unknown ? 'At least' : 'About'} ${plural(minutes, 'minute')} of music${unknown
      ? `, with ${plural(unknown, 'song')} not measured yet` : ''}.` : '',
  };
}

export async function showScreen(root, route, app) {
  const load = () => api(`/show${chosen ? `?setlist=${encodeURIComponent(chosen)}` : ''}`);
  let show;
  try { show = await load(); } catch (err) {
    if (!chosen || err.status !== 404) throw err;
    chosen = '';
    show = await load();
  }
  // The page is about the show: without an answer about the player there is just no button.
  let player = null;
  fetch('/player.json').then((r) => (r.ok ? r.json() : null)).catch(() => null).then((p) => { if (p && app.current(route)) { player = p; draw(); } });
  const status = h('p', { class: 'sr', role: 'status' });
  const body = h('div', {});
  fill(root, status, body);

  async function choose(id) {
    const before = chosen;
    chosen = id;
    try { show = await load(); } catch (err) { chosen = before; draw(); status.textContent = err.message; return; }
    if (!app.current(route)) return;
    draw();
    status.textContent = `${show.title}. ${verdict(show).line}`;
  }

  function row(s) {
    const good = !s.stops.length && !s.problem;
    return h('li', {},
      h('a', { href: songHref(s.ref), class: `s-${good ? 'approved' : 'check_again'}`, 'data-focus': `show-${s.ref}` },
        h('span', { class: 'row-no' }, s.position), h('span', { class: 'row-title' }, s.title),
        s.seconds !== null && h('span', { class: 'show-length quiet' }, `${s.measured ? '' : 'about '}${lasts(s.seconds)}`),
        (good || s.problem) && h('span', { class: 'big-state' }, mark(good ? 'approved' : 'missing'), good ? 'Can be played' : 'Cannot be read')),
      s.problem && h('p', { class: 'show-why' }, s.problem),
      s.stops.length > 0 && h('ul', { class: 'show-stops s-check_again', 'aria-label': `Missing for ${s.title}` }, h('li', { class: 'show-missing' }, 'Missing'), s.stops.map((line) => h('li', {},
        h('a', { href: songHref(s.ref, line.piece), 'data-focus': `show-${s.ref}-${line.piece}` }, SHORT[line.piece] || line.title)))));
  }

  function download() {
    const missing = show.songs.filter((s) => s.stops.length || s.problem);
    const query = new URLSearchParams({ setlist: show.chosen, click });
    const box = h('input', { type: 'checkbox', checked: click, 'data-focus': 'show-click',
      onchange: () => { click = box.checked; draw(); } });
    return h('section', { class: 'show-export', 'aria-labelledby': 'export-title' },
      h('h2', { id: 'export-title' }, 'The show for the player'),
      h('p', {}, 'One file for Ramba Player on the stage computer: every song in this order, with the count-in, the words, the pedal changes and the screens. Download it again after every change here.'),
      missing.length > 0 && h('p', { class: 'notice' }, `Not complete yet: ${missing.length > 5 ? `${missing.length} songs` : missing.map((s) => s.title).join(', ')} ${missing.length === 1 ? 'has' : 'have'} something missing.`),
      h('a', { class: 'btn primary', href: `${API}/show/gig?${new URLSearchParams({ setlist: show.chosen })}`, download: '', 'data-focus': 'show-gig' }, 'Download for the player'),
      player && h('p', { class: 'quiet' }, `No player on that computer yet? Version ${player.version}, for Windows. Later it can look for a new version itself.`),
      player && h('a', { class: 'btn', href: player.url, 'data-focus': 'show-player' }, `Get Ramba Player, ${weighs(player.bytes)}`),
      h('h2', {}, 'The show for Reaper'),
      h('p', {}, 'One zip with every song in this order, and a script that puts them in place. "READ ME FIRST" in it says how.'),
      h('label', { class: 'check' }, box, h('span', {}, 'With the click track of each song, muted')),
      h('a', { class: 'btn', href: `${API}/show/export?${query}`, download: '', 'data-focus': 'show-download' },
        `Download the show, about ${weighs(show.export.bytes)}`));
  }

  function draw() {
    const v = verdict(show);
    keepFocus(body, () => fill(body,
      h('div', { class: 'hero' }, h('h1', { tabindex: -1 }, show.title),
        show.setlists.length > 1 && h('label', { class: 'show-pick' }, h('span', {}, 'Setlist'),
          h('select', { 'data-focus': 'show-pick', onchange: (e) => choose(e.target.value) },
            show.setlists.map((s) => h('option', { value: s.id, selected: s.id === show.chosen },
              `${s.name}${s.played ? ' (already played)' : ''}`)))),
        !show.songs.length ? h('p', { class: 'lead' }, 'There are no songs in a setlist yet.')
          : h('p', { class: 'lead' }, `${v.all ? 'Every song can be played.' : v.line} ${v.length}`)),
      show.songs.length > 0 && h('ol', { class: 'plain-list big-order' }, show.songs.map(row)),
      show.unknown.length > 0 && h('p', { class: 'notice bad' }, `On the list, but not on the site: ${show.unknown.join(', ')}.`),
      show.cut.length > 0 && h('p', { class: 'quiet' }, `On the list but cut from the show: ${show.cut.join(', ')}.`),
      show.songs.length > 0 && download()));
  }
  draw();
  return { title: 'Show', async refresh() { const next = await load(); if (app.current(route)) { show = next; draw(); } } };
}
