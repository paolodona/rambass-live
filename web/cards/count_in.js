// The stick clicks before bar 1, made from the tempo.
import { showOutputs } from '../lib/outputs.js';
import { h } from '../lib/dom.js';
import { jobWidget } from '../lib/jobs.js';

/** It is made here, so uploading one does not lead. */
export const makes = true;

export function render(el, piece, song, ctx) {
  showOutputs(el, piece, song);
  const bars = Number(song.facts.count_in_bars) || 0;
  const own = (piece.outputs || []).some((o) => o.path.startsWith('render/count-in.'));
  if (!bars) return;
  const made = (piece.outputs || []).some((o) => o.path === 'render/sticks.wav');
  el.append(h('p', { class: 'quiet' }, own ? 'The gig plays your own count-in. The sticks are only the guide.' : 'Want something funnier than sticks? Make it in Reaper on the track COUNT-IN, over the sticks, and upload it here.'));
  el.append(jobWidget({ ref: song.ref, kind: 'count_in', ctx, primary: !made,
    label: made ? 'Make the sticks again' : 'Make the sticks', again: 'Make the sticks again' }).el);
}
