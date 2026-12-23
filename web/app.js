// The shell: who is signed in, which screen is up, and what happens when the signal goes.
import { api, takeReturn, SIGNIN } from './api.js';
import { h, fill } from './lib/dom.js';
import { parseRoute } from './lib/route.js';
import { button, problem, toast } from './lib/ui.js';
import { stopAll } from './lib/player.js';
import { setScreen } from './screens/set.js';
import { songScreen } from './screens/song.js';
import { showScreen } from './screens/show.js';
import { driveScreen, CAME_BACK } from './screens/drive.js';

const SCREENS = { set: setScreen, song: songScreen, show: showScreen, drive: driveScreen };
const root = document.getElementById('screen');
const top = document.getElementById('top');
const offline = document.getElementById('offline');

let me = null;
let turn = 0;
let live = null;
let loadedAt = 0;

const app = { get me() { return me; }, current: (route) => route.turn === turn };

function drawTop(name) {
  const link = (to, label, here) => h('a', { href: to, 'aria-current': here ? 'page' : undefined }, label);
  const out = button('Sign out', { class: 'small', onclick: async () => {
    try { await api('/auth/logout', { method: 'POST' }); location.assign(SIGNIN); } catch (err) {
      fill(root, problem(err));
    }
  } });
  fill(top, h('a', { class: 'brand', href: '#/' }, 'Ramba S.S.'),
    h('nav', { 'aria-label': 'Main' }, link('#/', 'Set', name === 'set' || name === 'song'), link('#/show', 'Show', name === 'show'),
      link('#/drive', 'Google Drive', name === 'drive')),
    h('span', { class: 'who' }, me.name || me.email), out);
}

async function go(first = false) {
  const route = parseRoute(location.hash);
  // A link to another piece of the song already on screen only moves the page.
  if (route.name === 'song' && live && live.ref === route.ref && route.piece && live.view.jump(route.piece)) return;
  route.turn = turn += 1;
  live = null;
  stopAll();
  drawTop(route.name);
  const page = h('div', { class: `page p-${route.name}` }, h('p', { class: 'loading' }, 'Loading'));
  fill(root, page);
  if (!SCREENS[route.name]) {
    fill(page, h('h1', { tabindex: -1 }, 'There is no page here'), h('p', {}, h('a', { href: '#/' }, 'Go to the set')));
    document.title = 'Not found, Ramba S.S. live';
    return;
  }
  try {
    const view = await SCREENS[route.name](page, route, app);
    if (route.turn !== turn) return;
    live = { ref: route.ref, view };
    loadedAt = Date.now();
    document.title = `${view.title}, Ramba S.S. live`;
    if (!(view.focus && view.focus()) && !first) { window.scrollTo(0, 0); page.querySelector('h1')?.focus({ preventScroll: true }); }
  } catch (err) {
    if (route.turn !== turn) return;
    const missing = err.status === 404 && route.name === 'song';
    fill(page, h('h1', { tabindex: -1 }, missing ? 'That song is not here' : 'This page did not load'), missing ? null : problem(err),
      h('div', { class: 'buttons' }, !missing && button('Try again', { class: 'primary', onclick: () => go() }), h('a', { class: 'btn', href: '#/' }, 'Go to the set')));
  }
}

async function catchUp() {
  if (!live || document.hidden || !navigator.onLine || Date.now() - loadedAt < 30000) return;
  loadedAt = Date.now();
  try { await live.view.refresh?.(); } catch { /* the page still shows what it had */ }
}

function drawOffline() {
  offline.hidden = navigator.onLine;
  offline.textContent = navigator.onLine ? '' : 'You are offline. This page may be out of date, and nothing can be saved until you are back.';
}

document.getElementById('skip').addEventListener('click', () => { root.focus(); root.scrollIntoView(); });
window.addEventListener('hashchange', () => { if (me) go(); });      // before that, start() is still on its way
window.addEventListener('online', () => { drawOffline(); loadedAt = 0; if (live) catchUp(); else if (me) go(); });
window.addEventListener('offline', drawOffline);
document.addEventListener('visibilitychange', catchUp);

async function start() {
  drawOffline();
  try { me = await api('/me'); } catch (err) {
    fill(root, h('h1', {}, 'The site did not answer'), problem(err), button('Try again', { class: 'primary', onclick: start }));
    return;
  }
  const back = takeReturn();
  const drive = new URLSearchParams(location.search).get('drive');      // back from Google
  if (drive) {
    history.replaceState(null, '', '/#/drive');
    toast(CAME_BACK[drive] || 'Google Drive was not connected. Try again.');
  }
  if (back && !location.hash) history.replaceState(null, '', back);
  go(true);
}
start();
