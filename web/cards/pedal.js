// The GX-100 changes: which sound, from which Reaper bar.
import { pedalCard } from '../editors/pedal.js';

/** It is written here, so uploading a file does not lead. */
export const makes = true;

export const render = (el, piece, song, ctx) => { pedalCard(el, piece, song, ctx); };

export function action(piece) {
  if (piece.state !== 'missing') return null;
  return { label: 'List the pedal changes', run: (el) => {
    const first = el.querySelector('.pedal-part button, .pedal > button') || el.querySelector('button');
    first?.focus(); first?.scrollIntoView({ block: 'center' });
  } };
}
