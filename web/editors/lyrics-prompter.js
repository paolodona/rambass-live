// The teleprompter: what the singer reads. Longer lines than the video, the next ones always in
// sight, going up by one as soon as the top one has passed. Here to try it and to choose the lines.
import { h, fill, keepFocus } from '../lib/dom.js';
import { act, button, problem } from '../lib/ui.js';
import { songPath } from '../api.js';
import { prompterStage, SIZES } from '../lib/prompter-stage.js';
import * as m from './lyrics-model.js';
import { choices, defaultSound, sound } from './lyrics-sound.js';
import { fullScreen } from './lyrics-watch-full.js';

const SIZE = 'prompter.size';
if (globalThis.document?.head) document.head.append(h('link', { rel: 'stylesheet', href: '/web/lib/prompter.css' }));
/** The preview on the Lyrics card, with its own player. */
export function prompterPanel(song, ctx) {
  const path = `${songPath(song.ref)}/teleprompter`;
  const el = h('div', { class: 'tp-panel' }, h('p', { class: 'loading' }, 'Opening the teleprompter'));
  let data = null; let choosing = false; let size = ctx.drafts?.get(SIZE) ?? 2;
  const stage = prompterStage(); stage.size(size);
  const said = h('div', { class: 'ly-sound-said', role: 'status' });
  const slot = h('div', { class: 'slot' }); const list = h('div', {});
  let frame = 0;
  const snd = sound(song.ref, { onChange: () => { if (!frame) run(); }, say: (what) => fill(said, what) });
  const sounds = [defaultSound(song, choices(song))].filter(Boolean);
  const play = button('Play', { class: 'ly-play', 'data-focus': 'tp-play', onclick: () => snd.toggle({ whole: true }) });
  const bar = h('input', { type: 'range', min: 0, max: 1, step: 0.1, value: 0, 'aria-label': 'Position in the teleprompter', oninput: () => snd.seek(Number(bar.value)) });
  const clock = h('span', { class: 'ly-clock' });
  function paint() {
    const at = snd.now(); const on = snd.playing();
    stage.show(snd.now({ heard: true }));
    play.textContent = on ? 'Pause' : 'Play'; play.classList.toggle('on', on);
    const total = Math.max(snd.end() || 0, data?.lines.at(-1)?.end || 0, 1);
    if (Number(bar.max) !== total) bar.max = total;
    bar.value = at; clock.textContent = m.stamp(at * 1000, 0);
  }
  function run() { frame = 0; paint(); if (snd.playing()) { if (!el.isConnected) snd.pause(); else frame = requestAnimationFrame(run); } }

  function take(next) {
    data = next; stage.open(data);
    drawLines(); paint();
  }
  const grow = (by) => { size = Math.min(SIZES.length - 1, Math.max(0, size + by)); ctx.drafts?.set(SIZE, size); stage.size(size); };
  const starts = () => data.lines.map((l) => l.parts[0].word);
  const send = (btn, method, json) => act(btn, slot, async () => {
    try { take(await ctx.api(path, { method, ...(json ? { json } : {}) })); } catch (err) {
      if (err.status === 409) take(await ctx.api(path));
      throw err;
    }
  });
  /** Press a phrase: a line starts there, or no longer does. */
  function toggle(btn, word) {
    const now = starts();
    return send(btn, 'PUT', { lyrics: data.lyrics, starts: now.includes(word) ? now.filter((n) => n !== word) : [...now, word].sort((a, b) => a - b) });
  }
  function drawLines() {
    keepFocus(list, () => fill(list, choosing && [
      h('p', { class: 'quiet' }, 'Press a phrase to start a new line there. Press the first phrase of a line to join it to the line above.'),
      h('ol', { class: 'tp-lines' }, data.lines.map((l, i) => h('li', {}, l.parts.map((p, k) => {
        const btn = h('button', { type: 'button', class: 'tp-part', lang: 'it', 'data-focus': `tp-${p.word}`, 'aria-pressed': k ? 'false' : 'true', disabled: !i && !k, onclick: () => toggle(btn, p.word) }, p.text);
        return btn;
      })))),
      data.by_hand && button('Let the site choose the lines', { 'data-focus': 'tp-auto', onclick: (event) => send(event.currentTarget, 'DELETE') })]));
  }
  async function open() {
    try {
      const next = await ctx.api(path);
      if (!next?.lines) return;
      if (sounds.length) {
        const item = sounds[0]; const own = ctx.drafts?.get(`${song.ref}.lyrics.sound`)?.bar1;
        snd.choose(item, item.clock !== 'recording' ? [[0, next.count_in]]
          : next.recording.how !== 'measured' && typeof own === 'number' ? [[own, next.count_in]] : next.recording.pairs);
      }
      const choose = button('Choose the lines', { 'data-focus': 'tp-choose', 'aria-expanded': 'false', onclick: () => { choosing = !choosing; choose.setAttribute('aria-expanded', String(choosing)); drawLines(); } });
      fill(el, stage.el, sounds.length > 0 ? h('div', { class: 'ly-transport' }, play, bar, clock) : h('p', { class: 'quiet' }, song.on_click?.why), said,
        h('div', { class: 'buttons' }, fullScreen(stage.el), button('A−', { 'aria-label': 'Smaller letters', onclick: () => grow(-1) }), button('A+', { 'aria-label': 'Bigger letters', onclick: () => grow(1) }), choose),
        slot, list);
      take(next);
    } catch (err) { fill(el, problem(err), button('Try again', { onclick: open })); }
  }
  open();
  return el;
}
