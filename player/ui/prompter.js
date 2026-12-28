// What the band sees: which song is next, the count-in, the words as they go by, the beat, and how
// many bars are left. There is no click in anybody's ears, so this is where time can be seen.
import { h, fill } from '/shared/lib/dom.js';
import { prompterStage } from '/shared/lib/prompter-stage.js';
import { follower, whereIs } from '/lib/clock.js';

const { gig } = window; const clock = follower(); const stage = prompterStage();
const title = h('b'); const section = h('span', { class: 'soft' }); const left = h('span', { class: 'left push' }); const dots = h('span', { class: 'dots' }); const top = h('div', { class: 'bar' }, title, section, left, dots);
const name = h('h1'); const go = h('p', { class: 'go' }); const facts = h('p', { class: 'first' }); const first = h('p', { class: 'first' }); const wait = h('div', { class: 'wait' }, facts, name, go, first);
const sung = h('div', { class: 'sung' }); const alarms = h('div', { class: 'alarm', hidden: true });
const how = h('p', { class: 'how' }, 'Space starts, hold Esc to leave'); wait.append(how);
const hint = h('div', { class: 'hint', hidden: true }); const exit = h('div', { class: 'exit', hidden: true });
document.body.append(h('div', { class: 'prompter' }, top, stage.el, wait, sung, alarms, hint, exit));
let view = null; let song = null; let at = -1; let bar = 0;

function open(next) {
  song = next; if (!song) return;
  title.textContent = song.title;
  // Without timed words the names of the sections go by instead: better than an empty screen.
  const lines = song.prompter.length ? song.prompter : song.sections.map((s, i) => ({ start: s.at, end: song.sections[i + 1]?.at ?? (song.length || s.at + 10), text: `[${s.name}]` }));
  stage.open({ lines: lines.map((l) => ({ ...l, parts: [{ text: l.text }] })), bar_seconds: song.bar_seconds, clicks: song.clicks, count_in: song.count_in });
  sung.textContent = song.words || (song.silent && song.prompter.length ? song.prompter.map((l) => l.text).join('\n') : song.title);
}
// Chromium stops the frames of a window it thinks nobody sees; the second hand never stops.
function frame() { requestAnimationFrame(frame); draw(); }
function draw() {
  if (!song) return;
  const { phase, index } = view.state; const waiting = phase === 'waiting' || phase === 'over'; const still = song.silent && !waiting;
  const on = !waiting && !still; const running = clock.running && at === index;
  wait.hidden = !waiting; sung.hidden = !still; stage.el.hidden = !on; top.hidden = waiting;
  if (still) { section.textContent = 'Tap when it is over'; left.textContent = ''; dots.hidden = true; }
  if (!on) return;
  const t = running ? clock.at(performance.now()) : 0; stage.show(t);
  const w = whereIs(song, t); dots.hidden = !w.beats;
  section.textContent = phase === 'stopping' ? 'Stopping' : !w.section ? `First: ${w.next}` : w.next ? `${w.section}, then ${w.next}` : w.section;
  left.textContent = w.bars ? String(w.bars) : '';
  if (bar !== w.beats) { bar = w.beats; fill(dots, Array.from({ length: bar }, () => h('i'))); }
  [...dots.children].forEach((d, i) => d.classList.toggle('on', i + 1 === w.beat)); dots.style.setProperty('--fresh', w.fresh.toFixed(2));
}
function words() {
  const { state, show, alarms: bad } = view; const s = show?.songs[state.index];
  alarms.hidden = !bad.length; alarms.textContent = bad.join('. ');
  if (!s) return;
  const over = state.phase === 'over';
  facts.textContent = over ? '' : [`${state.index + 1} of ${show.songs.length}`, s.silent ? '' : `${Math.round(s.bpm)} BPM`, s.clicks.length ? `${s.clicks.at(-1)[1]} ${s.clicks.at(-1)[1] === 1 ? 'bar' : 'bars'} count-in` : 'no count-in', s.pedal[0]?.name].filter(Boolean).join('  ·  ');
  name.textContent = over ? 'That was the show' : s.title;
  first.textContent = !over && s.prompter[0] ? `“${s.prompter[0].text}”` : '';
  go.textContent = over ? '' : s.silent ? 'Ready. Nothing plays in this one' : 'Ready. Tap to start';
}
// ── the way out: said when somebody looks for it, and never in the way of the words for long ──
let hiding = null; let holding = false; let shut = null; let moved = 0; let last = null;
const plays = () => view && (view.state.phase === 'playing' || view.state.phase === 'stopping');
function tellHow() {
  hint.hidden = false; hint.classList.toggle('holding', holding);
  hint.textContent = holding ? plays() ? 'Keep holding Esc: the song stops' : 'Keep holding Esc: leaving the show' : plays() ? 'Hold Esc to stop the song' : 'Space starts. Hold Esc to leave';
  clearTimeout(hiding); if (!holding) hiding = setTimeout(() => { hint.hidden = true; }, 3000);
}
const press = (text, fn, more) => h('button', { type: 'button', onclick: (e) => { e.target.blur(); fn(); }, ...more }, text);
function hideExit() { exit.hidden = true; exit.classList.remove('sure'); document.body.classList.remove('mouse'); moved = 0; last = null; }
const later = (ms) => { clearTimeout(shut); shut = setTimeout(hideExit, ms); };
function showExit() {
  if (exit.hidden) { exit.hidden = false; document.body.classList.add('mouse'); fill(exit, press('Exit', () => { if (plays()) sure(); else gig.send('leave'); })); }
  if (!exit.classList.contains('sure')) later(3000);
}
// A song that plays takes a second click: a stray one must not stop the band.
function sure() { exit.classList.add('sure'); fill(exit, press('Stop the song and leave', () => { hideExit(); gig.send('leave'); }), press('Go on', hideExit, { class: 'plain' })); later(6000); }
// A mouse that only trembles on a loud stage shows nothing.
addEventListener('mousemove', (e) => {
  const now = performance.now(); if (last && now - last.t < 500) moved += Math.hypot(e.screenX - last.x, e.screenY - last.y); else moved = 0;
  last = { x: e.screenX, y: e.screenY, t: now }; if (moved > 60 || !exit.hidden) showExit();
});
gig.on((what, data) => {
  if (what === 'hint') tellHow();
  if (what === 'holding') { const was = holding; holding = data; if (holding) tellHow(); else if (was) { hint.hidden = true; } }
  if (what === 'view') {
    const before = song; const show = view?.show?.id; view = data; const next = data.show?.songs[data.state.index] || null;
    if (next?.ref !== before?.ref || show !== data.show?.id || next?.length !== before?.length) open(next); else song = next;
    stage.size(data.settings.size); words(); if (!data.onStage) { hideExit(); hint.hidden = true; }
  }
  if (what === 'clock') { at = data.index; clock.hear(data.at, performance.now(), data.running); }
});
frame(); setInterval(draw, 200); gig.send('ready');
