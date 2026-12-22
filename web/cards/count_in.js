// The stick clicks before bar 1.
import { h } from '../lib/dom.js';
import { showOutputs } from '../lib/outputs.js';
import { countInSeconds } from '../lib/clock.js';
import { plural } from '../lib/state.js';

export function render(el, piece, song) {
  showOutputs(el, piece, song);
  const bars = Number(song.facts.count_in_bars) || 0;
  if (!bars) return;
  const seconds = countInSeconds(song.facts);
  el.prepend(h('p', { class: 'quiet' },
    `${plural(bars, 'bar')} of ${song.facts.time_signature} at ${song.facts.bpm} BPM, ${seconds.toFixed(1)} seconds.`));
}
