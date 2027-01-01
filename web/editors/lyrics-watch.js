// Watch: the screen behind the band, with the song.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { lyricScreen } from './lyrics-screen.js';
import { prompterPanel } from './lyrics-prompter.js';

export function watchPane(app) {
  const { snd } = app;
  const screen = lyricScreen(app.song, app.ctx, app.data);
  const show = () => screen.show(snd.now({ heard: true }), app.cues, snd.playing());
  app.press = (id) => { const c = app.cues[app.index(id)]; if (c?.start !== null) { app.choose(id); snd.play(c.start / 1000, { whole: true }); } };
  const el = h('div', { class: 'ly-watch' }, screen.el,
    h('div', { class: 'buttons' }, button('Play from the top', { onclick: () => snd.play(0, { whole: true }) })),
    h('p', { class: 'quiet' }, 'During the count-in the title is up. Press a line to hear it.'));
  // The singer's lines, made from what is saved.
  if (app.data.version) {
    const box = h('div', {});
    el.append(h('details', { ontoggle: (event) => { if (event.target.open && !box.childNodes.length) fill(box, prompterPanel(app.song, app.ctx)); } },
      h('summary', {}, 'Teleprompter'), box));
  }
  return { el, draw: show, moved: show, tick: show, stop: screen.stop };
}
