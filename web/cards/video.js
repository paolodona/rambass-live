// The lyric video, or the title card for a song that only needs one: what there is, how it would
// look with the words of now, and the button that makes it.
import { h } from '../lib/dom.js';
import { showOutputs } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';
import { videoPreview } from '../editors/lyrics-preview.js';

/** It is made here, so uploading one does not lead. */
export const makes = true;

export function render(el, piece, song, ctx) {
  const outputs = piece.outputs || [];
  const titleOnly = song.title_only ?? song.origin === 'a-cappella';
  const made = outputs.some((o) => (titleOnly ? o.kind === 'image' : o.kind === 'video'));
  const make = (kind, label, primary) => jobWidget({ ref: song.ref, kind, label, primary, ctx, again: kind === 'video' ? 'Make the video again' : 'Make the title card again' }).el;
  showOutputs(el, piece, song);
  const timed = ['needs_listen', 'approved'].includes((song.pieces || []).find((p) => p.key === 'lyrics')?.state);
  const job = titleOnly ? make('title_card', 'Make the title card', !made)
    : timed ? make('video', 'Make the video', !made) : h('p', { class: 'quiet' }, 'Write and time all the lyrics first. Then the video can be made here.');
  if (made) {
    const box = h('div', {});
    const look = h('details', { ontoggle: () => { if (look.open && !box.childNodes.length) box.append(videoPreview(song, ctx, { titleOnly })); } },
      h('summary', {}, titleOnly ? 'How it would look now' : 'How it would look with the words of now'), box);
    el.append(look, job);
  } else el.prepend(videoPreview(song, ctx, { titleOnly }), job);
  if (!titleOnly) {
    el.append(h('details', {}, h('summary', {}, 'Only a title card'),
      h('p', { class: 'quiet' }, 'A still picture with the title, for as long as there is no video.'), make('title_card', 'Make the title card', false)));
  }
}
