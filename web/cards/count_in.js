// The stick clicks before bar 1, made from the tempo.
import { h } from '../lib/dom.js';
import { showOutputs } from '../lib/outputs.js';
import { countInSeconds } from '../lib/clock.js';
import { jobWidget } from '../lib/jobs.js';
import { plural } from '../lib/state.js';

/** It is made here, so uploading one does not lead. */
export const makes = true;

export function render(el, piece, song, ctx) {
  showOutputs(el, piece, song);
  const bars = Number(song.facts.count_in_bars) || 0;
  if (!bars) return;
  const seconds = countInSeconds(song.facts);
  const made = (piece.outputs || []).some((o) => o.path === 'render/sticks.wav');
  el.prepend(h('p', { class: 'quiet' },
    `${plural(bars, 'bar')} of ${song.facts.time_signature} at ${song.facts.bpm} BPM, ${seconds.toFixed(1)} seconds.`));
  el.append(jobWidget({ ref: song.ref, kind: 'count_in', ctx, primary: !made,
    label: made ? 'Make the count-in again' : 'Make the count-in', again: 'Make the count-in again' }).el);
}
