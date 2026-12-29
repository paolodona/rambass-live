// Watch: the screen behind the band, with the song.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { lyricStage } from './lyrics-stage.js';
import { prompterPanel } from './lyrics-prompter.js';

/** A button that fills the screen with `el`. An iPhone cannot, so there the page itself does it. */
export function fullScreen(el) {
  const out = button('Close full screen', { class: 'ly-out small', onclick: () => leave() });
  const leave = () => { el.classList.remove('full'); if (document.fullscreenElement) document.exitFullscreen(); };
  el.append(out);
  el.addEventListener('keydown', (event) => { if (event.key === 'Escape' && el.classList.contains('full')) { event.preventDefault(); event.stopPropagation(); leave(); } });
  document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) el.classList.remove('full'); });
  return button('Full screen', { onclick: async () => {
    el.classList.add('full');
    try { await el.requestFullscreen?.(); } catch { /* the page fills itself */ }
    out.focus();
  } });
}

export function watchPane(app) {
  const { snd } = app;
  const stage = lyricStage(app.song.ref, app.data);
  const show = () => stage.show(snd.now({ heard: true }), app.cues);
  app.press = (id) => { const c = app.cues[app.index(id)]; if (c?.start !== null) { app.choose(id); snd.play(c.start / 1000, { whole: true }); } };
  const el = h('div', { class: 'ly-watch' }, stage.el,
    h('div', { class: 'buttons' }, button('Play from the top', { onclick: () => snd.play(0, { whole: true }) }), fullScreen(stage.el)),
    h('p', { class: 'quiet' }, 'This is how the video will look. During the count-in the title is up. Press a line to hear it.'));
  // The singer's lines, made from what is saved.
  if (app.data.version) {
    const box = h('div', {});
    el.append(h('details', { ontoggle: (event) => { if (event.target.open && !box.childNodes.length) fill(box, prompterPanel(app.song, app.ctx)); } },
      h('summary', {}, 'Teleprompter'), box));
  }
  return { el, draw: show, moved: show, tick: show };
}
