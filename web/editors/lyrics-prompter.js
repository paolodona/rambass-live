// The teleprompter: what the singer reads. Longer lines than the video, the next ones always in
// sight, going up by one as soon as the top one has passed. Here to try it and to choose the lines.
import { h, fill, keepFocus } from '../lib/dom.js';
import { act, button, problem } from '../lib/ui.js';
import { songPath } from '../api.js';
import { barsToWait, countIn, scrolled, sung } from '../lib/prompter.js';
import { plural } from '../lib/state.js';
import * as m from './lyrics-model.js';
import { choices, sound } from './lyrics-sound.js';
import { fullScreen } from './lyrics-watch.js';

const SIZE = 'prompter.size';
const SIZES = [7, 9, 11, 13, 16, 19];           // of a hundred parts of the screen's height

/** `{el, show(seconds), size(n), open(song)}`: only the screen. */
export function prompterStage() {
  const words = h('div', { class: 'tp-words', lang: 'it' });
  const wait = h('p', { class: 'tp-wait' });
  const digit = h('b', {}); const pips = h('span', {}); const count = h('div', { class: 'tp-count', hidden: true, 'aria-hidden': 'true' }, digit, pips);
  const el = h('div', { class: 'tp', role: 'group', 'aria-label': 'Teleprompter' }, words, wait, count);
  let lines = []; let bar = 0; let rows = []; let now = -2; let last = 0; let clicks = []; let zero = 0;
  function show(t) {
    last = t;
    const up = scrolled(lines, t); const i = Math.floor(up);
    const a = rows[i]?.offsetTop || 0; const b = rows[i + 1]?.offsetTop ?? a;
    words.style.transform = `translateY(${-(a + (b - a) * (up - i))}px)`;
    const on = sung(lines, t);
    if (on !== now) { rows[now]?.classList.remove('now'); rows[on]?.classList.add('now'); now = on; }
    const c = countIn(clicks, zero, t);
    count.hidden = !c;
    if (c) {
      digit.textContent = String(c.beat); pips.textContent = Array.from({ length: c.bars }, (_, k) => (k < c.bar ? '●' : '○')).join(' ');
      count.classList.toggle('last', c.last); count.style.setProperty?.('--fresh', c.fresh.toFixed(3));
    }
    const left = c ? 0 : barsToWait(lines, t, bar); const text = left ? plural(left, 'bar') : '';
    if (wait.textContent !== text) wait.textContent = text;
  }
  return {
    el, show,
    /** `song`: what GET /teleprompter says. */
    open(song) {
      lines = song.lines; bar = song.bar_seconds; clicks = song.clicks || []; zero = song.count_in || 0; now = -2;
      rows = lines.map((l) => h('p', {}, l.parts.map((p) => p.text).join(' ')));
      fill(words, rows.length ? rows : h('p', {}, 'No timed words yet')); show(last);
    },
    size(n) { el.style.setProperty?.('--tp', `${SIZES[n]}cqh`); show(last); },
  };
}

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
  const sounds = choices(song);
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
      fill(el, stage.el, sounds.length > 0 && h('div', { class: 'ly-transport' }, play, bar, clock), said,
        h('div', { class: 'buttons' }, fullScreen(stage.el), button('A−', { 'aria-label': 'Smaller letters', onclick: () => grow(-1) }), button('A+', { 'aria-label': 'Bigger letters', onclick: () => grow(1) }), choose),
        slot, list);
      take(next);
    } catch (err) { fill(el, problem(err), button('Try again', { onclick: open })); }
  }
  open();
  return el;
}
