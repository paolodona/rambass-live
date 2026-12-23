// The parts of the song, placed by ear. Not a piece of its own: approving Song facts covers them.
import { h, fill } from '../lib/dom.js';
import { lend, hush } from '../editors/ear-room.js';

const boxes = new WeakMap();

export function render(el, piece, song, ctx) {
  let box = boxes.get(el);
  if (!box || el.childNodes[0] !== box.head) {
    box = { head: h('p', { class: 'quiet' }, 'Marking Song facts as done covers the sections too.'), ear: h('div', { class: 'ear-box' }) };
    boxes.set(el, box);
    fill(el, box.head, box.ear);
  }
  lend(box.ear, song, ctx, ['sections', 'bar1']);
}

export const leave = hush;
/** The tools are shared with Song facts, so they are fetched back each time this is shown. */
export const again = true;
