// The drum part: open the grid to listen and correct, or to write it. Under it, what is there.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { showOutputs } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';
import { API, songPath } from '../api.js';
import { draftKey, openDrums } from '../editors/drums.js';

const WORDS = { missing: 'Start the drum part', in_progress: 'Check the drum part', check_again: 'Check the drum part' };

/** It is written here, so uploading a file does not lead. */
export const makes = true;

/** Leads while there is work on the grid; a part that waits for a listen leads with Approve. */
export function action(piece, song, ctx) {
  const label = WORDS[piece.state];
  return label ? { label, run: () => { openDrums(song, ctx); } } : null;
}

const STUDIO = {
  current: 'Studio kit recording: up to date.',
  old: 'Studio kit recording: older than the drum part, so it does not have the last corrections.',
  none: 'Studio kit recording: not made yet. The grid plays the part on a simple kit.',
};

/** How the recording stands, and where it is not current, the job that makes it. */
function studio(piece, song, ctx) {
  const words = STUDIO[piece.studio];
  if (!words) return null;
  if (piece.studio === 'current') return h('p', { class: 'quiet' }, words);
  const job = jobWidget({ ref: song.ref, kind: 'drums_render', ctx, quietDone: true, primary: false,
    label: 'Record it on the studio kit', again: piece.studio === 'old' ? 'Record it again' : 'Record it on the studio kit' });
  return h('div', {}, h('p', { class: 'notice' }, words), job.el);
}

export function render(el, piece, song, ctx) {
  const outputs = h('div', { class: 'output' });
  const said = h('p', { class: 'quiet' });
  const grid = button(WORDS[piece.state] ? 'Open the drum grid' : 'Listen and correct on the grid', { 'data-focus': 'drums-open', onclick: () => openDrums(song, ctx) });
  fill(el, ctx.drafts?.get(draftKey(song.ref)) && h('p', { class: 'notice' }, 'You have changes to the drums that are not saved yet. They are on the grid.'),
    h('div', { class: 'dr-door' }, grid, said), studio(piece, song, ctx),
    piece.studio && h('p', {}, h('a', { class: 'btn small', href: `${API}${songPath(song.ref)}/drums/by-drum.mid`, download: '' }, 'Download MIDI with one track per drum')), outputs);
  showOutputs(outputs, piece, song);
  // How far the listening is. The card is complete without it.
  Promise.resolve(ctx.api(`/songs/${song.ref}/drums`)).then((page) => {
    const all = page?.start ? page.sections : [];
    if (all.length && piece.state !== 'missing') said.textContent = `${all.filter((s) => s.done).length} of ${all.length} sections checked by ear.`;
  }).catch(() => {});
}
