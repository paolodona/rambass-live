// The original recording: sending it, or a better one, at any time. The drums, the words and the
// tools that work by ear all start from it, so it must not depend on one card being stuck.
import { h } from './dom.js';
import { uploader } from './upload.js';

const kept = new WeakMap();   // the element it is shown in -> its uploader, so progress survives a redraw

/** The button, for `host`. `onDone` runs after the page was refreshed. */
export function recordingUpload(host, song, ctx, { lead = false, key = 'recording', onDone } = {}) {
  let up = kept.get(host);
  if (!up) { up = uploader(); kept.set(host, up); }
  const to = song.recording;
  const label = to?.base_version ? 'Upload a new version of the recording' : 'Upload the original recording';
  const after = onDone ? Object.create(ctx, { refresh: { value: async () => { await ctx.refresh(); await onDone(); } } }) : ctx;
  up.draw({ key, upload: to, state: lead ? 'missing' : '' }, song, after, { lead, label });
  return h('div', { class: 'buttons rec-up' }, up.el);
}
