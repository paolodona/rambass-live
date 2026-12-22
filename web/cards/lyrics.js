// The words, readable right here, following the sound when something lines up with them.
import { showOutputs } from '../lib/outputs.js';

export function render(el, piece, song) {
  // Only the words lead: the viewer brings its own player, with the vocals among the choices.
  const outputs = piece.outputs || [];
  const words = outputs.find((o) => o.kind === 'text');
  const lead = words ? [words] : outputs.slice(0, 1);
  showOutputs(el, piece, song, { lead, rest: outputs.filter((o) => !lead.includes(o)) });
}
