// The stick clicks before bar 1, made from the tempo.
import { showOutputs } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';

/** It is made here, so uploading one does not lead. */
export const makes = true;

export function render(el, piece, song, ctx) {
  showOutputs(el, piece, song);
  const bars = Number(song.facts.count_in_bars) || 0;
  if (!bars) return;
  const made = (piece.outputs || []).some((o) => o.path === 'render/sticks.wav');
  el.append(jobWidget({ ref: song.ref, kind: 'count_in', ctx, primary: !made,
    label: made ? 'Make the count-in again' : 'Make the count-in', again: 'Make the count-in again' }).el);
}
