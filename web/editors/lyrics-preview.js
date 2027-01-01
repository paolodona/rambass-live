// The video before it is made: the words as they are saved now, in the song's design, played
// along with whatever there is to listen to. A title card is still drawn as the card is made.
import { h, fill } from '../lib/dom.js';
import { button, problem } from '../lib/ui.js';
import { songPath } from '../api.js';
import * as m from './lyrics-model.js';
import { choices, defaultSound, sound } from './lyrics-sound.js';
import { lyricStage } from './lyrics-stage.js';
import { fullScreen } from './lyrics-watch-full.js';
import { lyricScreen } from './lyrics-screen.js';

export function videoPreview(song, ctx, { titleOnly = false } = {}) {
  const el = h('div', { class: 'ly-preview' }, h('p', { class: 'loading' }, 'Drawing the screen'));
  const open = async () => {
    try {
      const data = await ctx.api(`${songPath(song.ref)}/lyrics`);
      if (data?.screen) draw(data);
    } catch (err) { fill(el, problem(err), button('Try again', { onclick: open })); }
  };
  function draw(data) {
    if (titleOnly) {
      const stage = lyricStage(song.ref, { ...data, images: [], count_in: 1 });
      stage.show(0, []);
      fill(el, stage.el, h('div', { class: 'buttons' }, fullScreen(stage.el)));
      return;
    }
    const cues = m.fromServer(data.cues); const sounds = [defaultSound(song, choices(song))].filter(Boolean);
    const stage = lyricScreen(song, ctx, data, { only: 'design' });
    const said = h('div', { class: 'ly-sound-said', role: 'status' });
    let frame = 0;
    const paint = () => {
      const at = snd.now(); const on = snd.playing();
      stage.show(snd.now({ heard: true }), cues, on);
      play.textContent = on ? 'Pause' : 'Play'; play.classList.toggle('on', on);
      const total = Math.max(snd.end() || 0, (cues.at(-1)?.end || 0) / 1000, 1);
      if (Number(bar.max) !== total) bar.max = total;
      bar.value = at; bar.setAttribute('aria-valuetext', m.stamp(at * 1000, 0)); clock.textContent = m.stamp(at * 1000, 0);
    };
    const run = () => { frame = 0; paint(); if (snd.playing()) { if (!el.isConnected) snd.pause(); else frame = requestAnimationFrame(run); } };
    const snd = sound(song.ref, { onChange: () => { if (!frame) run(); }, say: (what) => fill(said, what) });
    snd.lag = ctx.drafts?.get('lyrics.device')?.lag || 0;
    const play = button('Play', { class: 'ly-play', 'data-focus': 'video-play', onclick: () => snd.toggle({ whole: true }) });
    const bar = h('input', { type: 'range', min: 0, max: 1, step: 0.1, value: 0, 'aria-label': 'Position in the preview', oninput: () => snd.seek(Number(bar.value)) });
    const clock = h('span', { class: 'ly-clock' });
    const pick = (item) => {
      const own = ctx.drafts?.get(`${song.ref}.lyrics.sound`)?.bar1;
      const pairs = item.clock !== 'recording' ? [[0, data.count_in]]
        : data.recording.how !== 'measured' && typeof own === 'number' ? [[own, data.count_in]] : data.recording.pairs;
      snd.choose(item, pairs);
    };
    if (sounds.length) pick(sounds[0]);
    const select = sounds.length > 1 && h('select', { onchange: () => pick(sounds[Number(select.value)]) }, sounds.map((s, i) => h('option', { value: i }, s.label)));
    fill(el, h('h4', {}, 'How it will look'), stage.el,
      sounds.length > 0 ? h('div', { class: 'ly-transport' }, play, bar, clock) : h('p', { class: 'quiet' }, song.on_click?.why), said,
      select && h('label', { class: 'pick' }, 'Listen to', select),
      h('p', { class: 'quiet' }, cues.length ? 'The title is up during the count-in, then the words. The video itself has no sound: the backing track plays it.' : 'There are no timed words yet, so only the title shows.'));
    paint();
  }
  open();
  return el;
}
