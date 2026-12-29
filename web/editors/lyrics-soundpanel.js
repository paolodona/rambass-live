// What is playing, how it lines up with the show, and how late the headphones are.
import { h } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { stamp } from './lyrics-model.js';

const secs = (s) => stamp(Math.abs(s) * 1000, 2);

/** One sentence that is always on the screen: which sound this is and what its times are worth. */
export function soundLine(app) {
  const { item } = app.snd;
  if (!item) return app.sounds.length ? `Nothing is chosen: ${app.song.on_click?.why || 'nothing here is on the click.'} Choose a sound under Sound.` : '';
  if (item.isBase) return 'Backing track. It starts after the count-in, so the lines land where the band plays them.';
  if (item.clock !== 'recording') return `${item.label}. It starts after the count-in, like the backing track.`;
  const later = app.sounds.some((s) => s.isBase) ? '' : ' No backing track yet: the lines may have to move when it comes.';
  if (app.isMeasured()) return `${item.label}, lined up with the show bar by bar. It is not stretched onto the click.${later}`;
  return `${item.label}, bar 1 at ${secs(app.bar1())}${app.bar1() || app.data.recording.how === 'saved' ? '' : ' (a guess, set it under Sound)'}.${later}`;
}

const steps = (label, fn) => [-100, -10, 10, 100].map((ms) => button(`${ms > 0 ? '+' : '−'}${Math.abs(ms)}`, {
  class: 'small', 'aria-label': `${label} ${Math.abs(ms)} milliseconds ${ms > 0 ? 'later' : 'earlier'}`, 'data-focus': `${label}${ms}`, onclick: () => fn(ms) }));

export function soundPanel(app, close) {
  const { snd, sounds, device } = app;
  const pick = h('select', { 'data-focus': 'ly-pick', onchange: () => app.listen(sounds[Number(pick.value)]) },
    sounds.map((s, i) => h('option', { value: i, selected: s === snd.item }, s.label)));
  const rows = [h('label', { class: 'pick' }, 'Listen to', pick)];
  if (snd.item?.isBase && sounds.some((s) => s.clock === 'recording')) rows.push(h('p', { class: 'quiet' }, 'No singing in the backing track? Choose the vocals or the recording, and line it up with bar 1.'));
  if (snd.item?.clock === 'recording' && !app.isMeasured()) {
    const timed = app.cues.some((c) => c.start !== null);
    const along = app.timedOn && typeof app.timedOn.bar1 === 'number';
    const move = h('input', { type: 'checkbox', checked: app.moveAlong ?? Boolean(along), onchange: () => { app.moveAlong = move.checked; } });
    const set = (at) => app.setBar1(Math.round(at * 1000) / 1000, timed && move.checked);
    rows.push(h('div', { class: 'ly-set' }, h('p', {}, h('b', {}, `Bar 1 is at ${app.bar1() < 0 ? '−' : ''}${secs(app.bar1())} in this recording`)),
      h('p', { class: 'quiet' }, 'Play it and press the button on the first beat after the count-in.'),
      h('div', { class: 'buttons' }, button('Bar 1 is now', { 'data-focus': 'ly-bar1', onclick: (event) => set(snd.map.toMedia(snd.momentOf(event))) }),
        steps('Bar 1', (ms) => set(app.bar1() + ms / 1000))),
      timed && h('label', { class: 'ly-check' }, move, 'Move the timed lines with it (yes if you timed them on this recording)')));
  }
  const late = h('b', {}, `${Math.round(device.lag * 1000)} ms`);
  const lag = (next) => { device.lag = Math.min(0.6, Math.max(0, Math.round(next * 100) / 100)); app.keepDevice(); late.textContent = `${Math.round(device.lag * 1000)} ms`; };
  rows.push(h('div', { class: 'ly-set' }, h('p', {}, 'Your headphones are late by ', late),
    h('p', { class: 'quiet' }, 'Bluetooth plays late, so taps land late. If every line you tap comes up late, raise this.'),
    h('div', { class: 'buttons' }, button('Cable or speaker', { class: 'small', onclick: () => lag(0) }), button('Bluetooth', { class: 'small', onclick: () => lag(0.2) }),
      button('−10', { class: 'small', 'aria-label': '10 milliseconds less', onclick: () => lag(device.lag - 0.01) }), button('+10', { class: 'small', 'aria-label': '10 milliseconds more', onclick: () => lag(device.lag + 0.01) }))));
  return h('div', { class: 'ly-soundpanel', role: 'group', 'aria-label': 'Sound' }, rows, button('Done', { onclick: close }));
}
