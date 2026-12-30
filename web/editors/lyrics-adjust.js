// Adjust: the lines on the picture of the sound. Drag them, nudge them, hear one over and over.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { barToShow, rulerBar } from '../lib/clock.js';
import { waveform } from '../lib/waveform.js';
import * as m from './lyrics-model.js';

const NUDGES = [-100, -10, 10, 100];

export function adjustPane(app) {
  const { snd } = app;
  const place = h('div', {}); const one = h('div', { class: 'ly-one' }); const many = h('div', { class: 'ly-many' });
  const el = h('div', { class: 'ly-adjust' }, place, one, many);
  let wave = null; let clock = null; let looping = false; let inputs = null; let scope = 'all'; let amount = '0.5';

  // A plain shift keeps the show's own clock on the picture. A recording that was measured bar by
  // bar has no single shift, so there the picture runs on the recording and the lines are moved.
  function heard() {
    wave?.destroy(); wave = null;
    const { item, map } = snd;
    if (!item) { fill(place); return; }
    clock = app.pairs(item).length < 2 ? { offset: map.toShow(0), to: (s) => s, from: (s) => s } : { offset: 0, to: map.toMedia, from: map.toShow };
    wave = waveform({ ref: app.song.ref, path: item.path, sha256: item.sha256, label: item.label, offset: clock.offset,
      seconds: clock.to(app.cues.reduce((t, c) => Math.max(t, c.end || 0), 0) / 1000), lines: bars(), overlays: overlays(), minLength: m.SHORTEST / 1000,
      describe: (s) => m.stamp(clock.from(s) * 1000), onSeek: (s) => snd.seek(clock.from(s)), onSelect: (id) => app.choose(id, { from: 'wave' }),
      onInput: (c) => drag(c), onChange: (c) => { drag(c); app.settle(); } });
    fill(place, wave.el); wave.setMedia(snd.media);
    const c = app.cues[app.index(app.chosen)]; const first = snd.now() < 0.01 ? app.cues.find((x) => x.start !== null)?.start : null;
    const at = clock.to((c?.start ?? first ?? snd.now() * 1000) / 1000);
    wave.zoomTo(at - 3, at + (place.clientWidth > 600 ? 12 : 5));
    if (c) wave.select(c.id);
  }
  function bars() {
    const { facts } = app.song; const out = [];
    for (let bar = 1; bar <= (Number(facts.bars) || 400); bar += 1) {
      const at = barToShow(bar, 1, facts);
      if (at === null) break;
      out.push({ at: clock.to(at), label: `Bar ${rulerBar(bar, facts)}`, strong: bar % 4 === 1 });
    }
    return out;
  }
  const overlays = () => app.cues.flatMap((c, i) => {
    if (c.start === null) return [];
    const go = m.limits(app.cues, i); const end = c.end ?? c.start + 1000;
    return [{ id: c.id, start: clock.to(c.start / 1000), end: clock.to(end / 1000), label: c.text.replace(/\n/g, ' ') || '(no words)',
      min: clock.to(go.min / 1000), ...(go.max === null ? {} : { max: clock.to(go.max / 1000) }), tone: i % 2 }];
  });
  function drag({ id, start, end, edge }) {
    const i = app.index(id); if (i < 0) return;
    const at = Math.round(clock.from(edge === 'end' ? end : start) * 1000);
    app.change(edge === 'body' ? m.moveLine(app.cues, i, at) : m.setEdge(app.cues, i, edge, at), `drag-${id}-${edge}`);
  }

  const line = () => app.cues[app.index(app.chosen)];
  const setTo = (edge, at) => app.change(edge === 'start' ? m.setStart(app.cues, app.index(app.chosen), at) : m.setEdge(app.cues, app.index(app.chosen), edge, at));
  function edgeRow(edge, label) {
    const input = h('input', { inputmode: 'decimal', autocomplete: 'off', 'aria-label': `${label}, minutes:seconds`, 'data-focus': `ly-${edge}`, onchange: () => {
      const at = m.readStamp(input.value);
      if (at === null) { app.say('Write a time like 1:02.35.'); input.setAttribute('aria-invalid', 'true'); return; }
      input.removeAttribute('aria-invalid'); setTo(edge, at); paintOne();
    } });
    return { input, el: h('div', { class: 'ly-edge' }, h('span', { class: 'ly-edge-name' }, label), input,
      NUDGES.map((ms) => button(`${ms > 0 ? '+' : '−'}${Math.abs(ms)}`, { class: 'small', 'data-focus': `ly-${edge}${ms}`, 'aria-label': `${label} ${Math.abs(ms)} milliseconds ${ms > 0 ? 'later' : 'earlier'}`, onclick: () => setTo(edge, line()[edge] + ms) })),
      button('Here', { class: 'small', 'data-focus': `ly-${edge}-here`, 'aria-label': `${label} where the sound is now`, onclick: (event) => setTo(edge, snd.momentOf(event) * 1000) })) };
  }
  const loopBtn = button('Loop this line', { 'data-focus': 'ly-loop', 'aria-pressed': 'false', onclick: () => { looping = !looping; paintLoop(); if (looping) snd.play(snd.loop[0]); else snd.pause(); } });
  function paintLoop() {
    const c = line(); if (!c || c.start === null) looping = false;
    snd.loop = looping ? [Math.max(snd.start(), c.start / 1000 - 0.3), (c.end ?? c.start + 1000) / 1000 + 0.2] : null;
    loopBtn.setAttribute('aria-pressed', looping ? 'true' : 'false'); loopBtn.textContent = looping ? 'Stop the loop' : 'Loop this line';
  }
  function step(by) {
    const timed = app.cues.filter((c) => c.start !== null); const at = timed.findIndex((c) => c.id === app.chosen);
    const c = timed[Math.min(timed.length - 1, Math.max(0, at + by))]; if (c) app.choose(c.id);
  }
  let drawnFor;
  function paintOne() {
    const c = line(); const kind = !c ? '' : c.start === null ? 'waits' : 'timed';
    if (drawnFor !== kind) {
      drawnFor = kind; inputs = null;
      if (!c) fill(one, h('p', {}, app.cues.length ? 'Press a line, here or in the list, to move it.' : 'There are no lines yet. Start under Words.'));
      else if (kind === 'waits') fill(one, h('p', {}, 'This line has no time yet.'), button('Tap from here', { onclick: () => { const i = app.index(app.chosen); app.go('tap'); app.press(app.cues[i].id); } }));
      else {
        inputs = { words: h('p', { class: 'ly-one-words', lang: 'it' }), start: edgeRow('start', 'Start'), end: edgeRow('end', 'End') };
        fill(one, inputs.words, inputs.start.el, inputs.end.el, h('div', { class: 'buttons' }, loopBtn, button('Line before', { class: 'small', onclick: () => step(-1) }), button('Line after', { class: 'small', onclick: () => step(1) })));
      }
    }
    if (!inputs) return;
    inputs.words.textContent = c.text;
    for (const edge of ['start', 'end']) if (document.activeElement !== inputs[edge].input || !inputs[edge].input.getAttribute('aria-invalid')) inputs[edge].input.value = m.stamp(c[edge], 3);
  }
  function shift(way) {
    const by = Math.round(Number(String(amount).replace(',', '.')) * 1000);
    if (!(by > 0)) { app.say('Write how many seconds, like 0.25.'); return; }
    const from = scope === 'all' ? 0 : app.index(app.chosen);
    if (from < 0) { app.say('Choose a line first.'); return; }
    app.change(m.shiftFrom(app.cues, from, way * by)); app.say(`Moved ${by / 1000} s ${way > 0 ? 'later' : 'earlier'}.`);
  }
  function drawMany() {
    const which = h('select', { 'aria-label': 'Which lines to move', onchange: () => { scope = which.value; } }, h('option', { value: 'all' }, 'All the lines'), h('option', { value: 'after' }, 'This line and all after it'));
    const by = h('input', { value: amount, inputmode: 'decimal', 'aria-label': 'By how many seconds', oninput: () => { amount = by.value; } });
    fill(many, h('div', { class: 'ly-shift' }, h('span', {}, 'Move'), which, h('span', {}, 'by'), by, h('span', {}, 'seconds'), button('Earlier', { class: 'small', onclick: () => shift(-1) }), button('Later', { class: 'small', onclick: () => shift(1) })),
      h('div', { class: 'buttons' }, button('Undo', { class: 'small', onclick: () => app.undo() }), button('Redo', { class: 'small', onclick: () => app.redo() })));
  }
  app.press = (id) => { app.choose(id); const c = line(); if (c?.start !== null && !looping) snd.seek(c.start / 1000); };
  drawMany();
  return {
    el, heard,
    draw() { if (!wave) heard(); wave?.setOverlays(overlays()); paintOne(); if (looping) paintLoop(); },
    chose(id, from) { if (from !== 'wave') wave?.select(id); paintOne(); if (looping) { paintLoop(); snd.play(snd.loop[0]); } },
    stop() { looping = false; snd.loop = null; wave?.destroy(); wave = null; },
    key(event) {
      if (event.target.closest('.wave')) return false;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { if (event.target.type === 'range') return false; step(event.key === 'ArrowDown' ? 1 : -1); return true; }
      if (event.key === 'l' || event.key === 'L') { loopBtn.click(); return true; }
      return false;
    },
  };
}
