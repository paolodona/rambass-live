// Tap: the song plays, and one press at the start of each line gives it its time.
import { h } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import * as m from './lyrics-model.js';

const RUN_UP = 3;           // seconds of song before a line that is done again

export function tapPane(app) {
  const { snd, device } = app;
  const small = h('span', { class: 'ly-tap-say' }); const big = h('span', { class: 'ly-tap-words', lang: 'it' }); const next = h('span', { class: 'ly-tap-next', lang: 'it' });
  const pad = h('button', { type: 'button', class: 'ly-tap', 'data-focus': 'ly-tap' }, small, big, next);
  const over = button('Line is over', { 'data-focus': 'ly-over', onclick: (event) => lift(event, true) });
  const undo = button('Undo last tap', { 'data-focus': 'ly-undo', onclick: takeBack });
  const hold = h('input', { type: 'checkbox', checked: device.hold, onchange: () => { device.hold = hold.checked; app.keepDevice(); } });
  const el = h('div', { class: 'ly-tapping' }, pad,
    h('div', { class: 'buttons' }, over, undo, h('label', { class: 'ly-check' }, hold, 'Hold while it is sung')),
    h('p', { class: 'quiet ly-wide' }, 'Space: the line starts. X: it is over. Backspace: undo the last tap. Left arrow: back 3 seconds.'),
    h('p', { class: 'quiet' }, 'Press a line in the list to do it again from there.'));
  let taps = []; let down = null; let lastDown = 0;

  const due = () => { while (app.cursor < app.cues.length && !app.cues[app.cursor].text.trim()) app.cursor += 1; return app.cues[app.cursor]; };
  function press(event) {
    if (!due()) { if (app.cues.length) app.go('adjust'); else app.go('words'); return; }
    if (!snd.playing()) { snd.play(); return; }
    const at = snd.momentOf(event) * 1000;
    if (at < 0) return;
    taps.push({ cursor: app.cursor, cues: app.cues });
    const i = app.cursor; app.cursor += 1; down = { i, at };
    app.timing(); app.change(m.tap(app.cues, i, at));
    globalThis.navigator?.vibrate?.(12);
    // By hand and not smoothly: the next one may come within half a second.
    draw();
  }
  /** The line that was tapped last is over. With `always`, a press on its own button. */
  function lift(event, always = false) {
    const i = app.cursor - 1; const at = snd.momentOf(event) * 1000;
    if (always) { if (i < 0 || !snd.playing()) return; } else if (!device.hold || !down || at - down.at < 120) { down = null; return; }
    down = null;
    taps.push({ cursor: app.cursor, cues: app.cues });
    app.change(m.release(app.cues, i, at));
  }
  function takeBack() {
    const last = taps.pop();
    if (!last) return;
    app.cursor = last.cursor; app.undo(); app.draw();
  }
  function runUp(i) {
    const c = app.cues[i];
    const before = app.cues.slice(0, i).findLast((x) => x.start !== null);
    const at = c.start ?? before?.end ?? before?.start ?? 0;
    snd.seek(Math.max(snd.start(), at / 1000 - RUN_UP));
  }
  function redo(i) {
    if (!app.cues[i]) return;
    app.cursor = i; taps = []; runUp(i); draw(); app.draw();
  }
  app.press = (id) => redo(app.index(id));

  pad.addEventListener('pointerdown', (event) => { if (event.button) return;
    // A finger going down does not count as permission to play sound, its click does.
    if (event.pointerType === 'touch' && !snd.playing()) { lastDown = 0; return; }
    lastDown = Date.now(); try { pad.setPointerCapture(event.pointerId); } catch { /* a made-up pointer */ } press(event); });
  pad.addEventListener('pointerup', (event) => lift(event));
  // A screen reader or Enter presses without a pointer. The click after a touch is not a second tap.
  pad.addEventListener('click', (event) => { if (Date.now() - lastDown > 1000) press(event); });
  pad.addEventListener('contextmenu', (event) => event.preventDefault());

  function draw() {
    const c = due(); const on = snd.playing(); const left = app.cues.slice(app.cursor).filter((x) => x.text.trim());
    small.textContent = !app.cues.length ? 'There are no words yet' : !c ? 'Every line has a time' : on ? 'Tap when this starts' : snd.now() > 0.5 ? 'Press to go on' : 'Press to start the song';
    big.textContent = !app.cues.length ? 'Go to Words' : c ? c.text : 'Go to Adjust';
    next.textContent = left[1] ? left[1].text : c ? 'the last one' : '';
    pad.classList.toggle('on', on && Boolean(c));
    pad.disabled = !app.sounds.length && Boolean(c);
    undo.toggleAttribute?.('disabled', !taps.length);
    over.toggleAttribute?.('disabled', app.cursor < 1);
  }
  // Going on with a song that is half done: start just before where it stopped, not at the top.
  if (snd.now() < 0.01 && app.cursor > 0 && app.cues[app.cursor]) runUp(app.cursor);
  return {
    el, draw, moved: draw, redo,
    sought(at) { app.cursor = m.dueAt(app.cues, at * 1000); taps = []; app.draw(); },
    stop() { app.change(m.closed(app.cues), 'close'); if (snd.playing()) snd.pause(); },
    key(event) {
      if (event.key === ' ') { if (!event.repeat) press(event); return true; }
      if (event.key === 'x' || event.key === 'X') { if (!event.repeat) lift(event, true); return true; }
      if (event.key === 'Backspace') { takeBack(); return true; }
      if (event.key === 'ArrowLeft' && event.target.type !== 'range') { const at = snd.now() - RUN_UP; snd.seek(at); this.sought(at); return true; }
      return false;
    },
    keyup(event) { if (event.key !== ' ') return false; lift(event); return true; },
  };
}
