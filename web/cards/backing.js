// The backing track the band plays to. It starts after the count-in. A song whose drums came off
// the record can also have that recording split, to hear or mix the instruments one by one.
import { h } from '../lib/dom.js';
import { showOutputs } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';
import { recordingUpload } from '../lib/recording.js';

/** One project per song: made once by hand, then the site keeps it up to date by itself. */
function reaperProject(el, piece, song, ctx) {
  const path = `reaper/${song.ref.split('/')[1].replace(/^[0-9]+-/, '')}.RPP`;
  const made = (piece.outputs || []).some((o) => o.path === path);
  el.append(h('details', { open: made }, h('summary', {}, 'Reaper project'),
    h('p', { class: 'quiet' }, made
      ? 'New drums, backing tracks, sections and tempo go into it by themselves. Your plugins, levels and own tracks stay. If it is open in Reaper, open it again to see what is new.'
      : 'Makes one project with the drums, the backing tracks, the count-in, the click and a marker for every section. It appears in the Reaper folder of this song in Drive.'),
    jobWidget({ ref: song.ref, kind: 'reaper_project', ctx, primary: false,
      label: made ? 'Update it now' : 'Make the Reaper project', again: 'Update it now' }).el));
}

export function render(el, piece, song, ctx) {
  showOutputs(el, piece, song);
  reaperProject(el, piece, song, ctx);
  if (song.origin !== 'extracted') return;
  const whole = jobWidget({ ref: song.ref, kind: 'stems', ctx, primary: false,
    label: 'Split the recording', again: 'Split it again' });
  el.append(h('details', {}, h('summary', {}, 'The instruments of the recording, one by one'),
    h('p', { class: 'quiet' }, 'Splits the recording into drums, bass, voice and the rest. It takes some minutes, and the page does not have to stay open.'),
    whole.el, !song.recording?.base_version && recordingUpload(el, song, ctx, { key: 'recording-split' })));
}
