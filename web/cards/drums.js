// The drum part: open the grid to listen and correct, or to write it. Under it, what is there.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { showOutputs } from '../lib/outputs.js';
import { draftKey, openDrums } from '../editors/drums.js';

const WORDS = { missing: 'Start the drum part', in_progress: 'Check the drum part', check_again: 'Check the drum part' };

/** It is written here, so uploading a file does not lead. */
export const makes = true;

/** Leads while there is work on the grid; a part that waits for a listen leads with Approve. */
export function action(piece, song, ctx) {
  const label = WORDS[piece.state];
  return label ? { label, run: () => { openDrums(song, ctx); } } : null;
}

export function render(el, piece, song, ctx) {
  const outputs = h('div', { class: 'output' });
  const said = h('p', { class: 'quiet' });
  const grid = button(WORDS[piece.state] ? 'Open the drum grid' : 'Listen and correct on the grid', { 'data-focus': 'drums-open', onclick: () => openDrums(song, ctx) });
  fill(el, ctx.drafts?.get(draftKey(song.ref)) && h('p', { class: 'notice' }, 'You have changes to the drums that are not saved yet. They are on the grid.'),
    h('div', { class: 'dr-door' }, grid, said), outputs);
  showOutputs(outputs, piece, song);
  // How far the listening is. The card is complete without it.
  Promise.resolve(ctx.api(`/songs/${song.ref}/drums`)).then((page) => {
    const all = page?.start ? page.sections : [];
    if (all.length && piece.state !== 'missing') said.textContent = `${all.filter((s) => s.done).length} of ${all.length} sections checked by ear.`;
  }).catch(() => {});
}
