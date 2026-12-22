// The backing track the band plays to. It starts after the count-in. A song whose drums came off
// the record can also have that recording split, to hear or mix the instruments one by one.
import { h } from '../lib/dom.js';
import { showOutputs } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';
import { recordingUpload } from '../lib/recording.js';

export function render(el, piece, song, ctx) {
  showOutputs(el, piece, song);
  if (song.origin !== 'extracted') return;
  const whole = jobWidget({ ref: song.ref, kind: 'stems', ctx, primary: false,
    label: 'Split the recording', again: 'Split it again' });
  el.append(h('details', {}, h('summary', {}, 'The instruments of the recording, one by one'),
    h('p', { class: 'quiet' }, 'Splits the recording into drums, bass, voice and the rest. It takes some minutes, and the page does not have to stay open.'),
    whole.el, !song.recording?.base_version && recordingUpload(el, song, ctx, { key: 'recording-split' })));
}
