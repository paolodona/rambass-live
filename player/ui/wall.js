// The LED wall: the film of a song, or its words drawn here, and the title in between. It follows
// the sound; when this window falls over, it comes back at the right place.
import { h, fill } from '/shared/lib/dom.js';
import { follower } from '/lib/clock.js';

const { gig } = window; const clock = follower();
const film = h('video', { muted: true, playsinline: true, preload: 'auto' }); film.muted = true;
const card = h('div', { class: 'card' }); const words = h('div', { class: 'words' }); const dark = h('div', { class: 'dark off' });
const hold = h('div', { class: 'holding off' }); let held = '';
const root = h('div', { class: 'wall' }, film, card, words, hold, dark); document.body.append(root);
let view = null; let song = null; let loaded = ''; let shown = null; let night = false; let at = -1;

/** The holding picture or film, read once and kept in memory, looping until the first song. */
async function fetchHolding() {
  const wanted = view?.settings.holding || null;
  if ((wanted?.file || '') === held) return;
  held = wanted?.file || ''; const old = hold.firstChild; hold.replaceChildren(); if (old?.src) URL.revokeObjectURL(old.src);
  if (!wanted) return;
  try {
    const r = await fetch('/holding'); if (!r.ok) throw new Error(`${wanted.name} is not there`);
    const url = URL.createObjectURL(await r.blob()); if (held !== wanted.file) { URL.revokeObjectURL(url); return; }
    const movie = /\.(mp4|webm)$/.test(wanted.file); const el = h(movie ? 'video' : 'img', movie ? { src: url, loop: true, playsinline: true } : { src: url, alt: '' });
    if (movie) el.muted = true; hold.replaceChildren(el); showHolding();
  } catch (err) { held = ''; gig.send('log', `holding picture: ${err.message}`); }
}
function showHolding() {
  const on = !!view?.state.holding && !!hold.firstChild; hold.classList.toggle('off', !on);
  const movie = hold.querySelector('video'); if (movie) { if (on && movie.paused) movie.play().catch(() => {}); else if (!on && !movie.paused) movie.pause(); }
}
async function open(next) {
  song = next; words.textContent = ''; shown = null; card.replaceChildren(); loaded = ''; film.pause(); if (film.src) { URL.revokeObjectURL(film.src); film.removeAttribute('src'); film.load(); }
  if (!song) return;
  const base = `show://${view.show.id}/`;
  fill(card, song.files.card ? h('img', { src: base + song.files.card.path, alt: '' }) : song.title);
  if (song.files.video) {     // the whole film in memory: no disk while the band plays
    try { const r = await fetch(base + song.files.video.path); const url = URL.createObjectURL(await r.blob()); if (song === next) { film.src = url; loaded = url; } else URL.revokeObjectURL(url); } catch (err) { gig.send('log', `${next.title}: ${err.message}`); }
  }
}
// Chromium stops the frames of a window it thinks nobody sees; the second hand never stops.
function frame() { requestAnimationFrame(frame); draw(); }
function draw() {
  if (!song) return;
  const t = clock.at(performance.now()) - (view.settings.wallDelay || 0) / 1000; const on = clock.running && at === view.state.index;
  const watch = on && loaded && t < film.duration;
  if (watch) {
    const off = film.currentTime - t;
    if (film.paused) { film.currentTime = Math.max(0, t); film.play().catch(() => {}); }
    else if (Math.abs(off) > 0.4) film.currentTime = t + 0.05;
    else film.playbackRate = Math.abs(off) > 0.03 ? Math.min(1.05, Math.max(0.95, 1 - off * 0.5)) : 1;
  } else if (!film.paused) film.pause();
  const cue = on && !loaded ? song.wall.find((c) => c.start <= t && t < c.end) : null;
  if (cue !== shown) { shown = cue; words.textContent = cue ? cue.text : ''; words.classList.toggle('long', !!cue && cue.text.length > 34); }
  film.classList.toggle('off', !watch);
  // Before the song and in the count-in the title is up, unless the count-in has words of its own.
  card.classList.toggle('off', !!cue || !!watch || (on && t >= song.count_in && !song.silent));
  dark.classList.toggle('off', !night && view.state.phase !== 'over');
}
gig.on((name, data) => {
  if (name === 'view') { const before = song?.ref; const show = view?.show?.id; view = data; const next = data.show?.songs[data.state.index] || null; if (next?.ref !== before || show !== data.show?.id) open(next); fetchHolding(); showHolding(); }
  if (name === 'clock') { at = data.index; clock.hear(data.at, performance.now(), data.running); }
  if (name === 'dark') night = !night;
});
frame(); setInterval(draw, 200); gig.send('ready');
