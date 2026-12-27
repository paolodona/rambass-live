// What the band sees: which song is next, the count-in, the words as they go by, the beat, and how
// many bars are left. There is no click in anybody's ears, so this is where time can be seen.
import { h, fill } from '/shared/lib/dom.js';
import { prompterStage } from '/shared/lib/prompter-stage.js';
import { follower, whereIs } from '/lib/clock.js';

const { gig } = window; const clock = follower(); const stage = prompterStage();
const title = h('b'); const section = h('span', { class: 'soft' }); const left = h('span', { class: 'left push' }); const dots = h('span', { class: 'dots' }); const top = h('div', { class: 'bar' }, title, section, left, dots);
const name = h('h1'); const go = h('p', { class: 'go' }); const facts = h('p', { class: 'first' }); const first = h('p', { class: 'first' }); const wait = h('div', { class: 'wait' }, facts, name, go, first);
const sung = h('div', { class: 'sung' }); const alarms = h('div', { class: 'alarm', hidden: true });
document.body.append(h('div', { class: 'prompter' }, top, stage.el, wait, sung, alarms));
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
gig.on((what, data) => {
  if (what === 'view') {
    const before = song; const show = view?.show?.id; view = data; const next = data.show?.songs[data.state.index] || null;
    if (next?.ref !== before?.ref || show !== data.show?.id || next?.length !== before?.length) open(next); else song = next;
    stage.size(data.settings.size); words();
  }
  if (what === 'clock') { at = data.index; clock.hear(data.at, performance.now(), data.running); }
});
frame(); setInterval(draw, 200); gig.send('ready');
