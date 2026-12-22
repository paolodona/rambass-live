// Sending a finished file for a piece. The server says where it goes (`piece.upload`); the file
// travels in parts, so a lost signal costs one part, and nothing in the song changes until the
// whole of it has arrived.
import { api, songPath, ApiError } from '../api.js';
import { h, fill } from './dom.js';
import { button, act, toast } from './ui.js';
import { Sha256 } from './sha256.js';

const ending = (name) => (/\.[^./]+$/.exec(String(name).toLowerCase()) || [''])[0];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let sending = 0;
globalThis.addEventListener?.('beforeunload', (event) => { if (sending) event.preventDefault(); });

export function targetFor(to, name) {
  return ending(to.path) ? to.path : to.path + ending(name);
}

/** Try again when the signal or the server hiccups; every part is safe to send twice. */
async function patiently(fn, pause) {
  for (let i = 0; ; i += 1) {
    try { return await fn(); } catch (err) {
      if (i >= 4 || !(err.offline || err.status >= 500)) throw err;
      await sleep(pause * (i + 1));
    }
  }
}

export async function sendFile(ref, to, file, { onProgress = () => {}, pause = 2000 } = {}) {
  if (!to.accept.includes(ending(file.name))) {
    throw new ApiError(0, { error: 'wrong_file' }, `Choose a ${to.accept.join(' or ')} file.`);
  }
  if (!file.size) throw new ApiError(0, { error: 'wrong_file' }, 'That file is empty.');
  const job = await api(`${songPath(ref)}/uploads`, { method: 'POST', json: {
    path: targetFor(to, file.name), size: file.size, base_version: to.base_version, note: `Uploaded as ${file.name}`.slice(0, 400) } });
  const digest = new Sha256();
  sending += 1;
  try {
    const parts = Math.ceil(file.size / job.chunk_size);
    for (let n = 0; n < parts; n += 1) {
      const part = file.slice(n * job.chunk_size, (n + 1) * job.chunk_size);
      digest.update(new Uint8Array(await part.arrayBuffer()));
      await patiently(() => api(`/uploads/${job.id}/chunks/${n}`, { method: 'PUT', body: part,
        headers: { 'Content-Type': 'application/octet-stream' } }), pause);
      onProgress((n + 1) / parts);
    }
    return await patiently(() => api(`/uploads/${job.id}/finish`, { method: 'POST', json: { sha256: digest.hex() } }), pause);
  } finally { sending -= 1; }
}

/** The upload button of one card. It keeps its place and its progress while the card around it
 * is drawn again. */
export function uploader() {
  const el = h('div', { class: 'upload' });
  let busy = false;
  function draw(piece, song, ctx, { lead = true, label = '' } = {}) {
    if (busy) return;
    const to = piece.upload;
    if (!to) { fill(el); return; }
    const wanted = lead && ['missing', 'in_progress'].includes(piece.state);
    const slot = h('div', { class: 'slot' });
    const note = h('p', { class: 'quiet', role: 'status' });
    const input = h('input', { type: 'file', accept: to.accept.join(','), hidden: true, onchange: () => {
      const file = input.files[0];
      input.value = '';
      if (!file) return;
      act(btn, slot, async () => {
        busy = true;
        note.textContent = 'Sending 0%. Keep this page open.';
        try {
          await sendFile(song.ref, to, file, { onProgress: (x) => {
            note.textContent = x < 1 ? `Sending ${Math.round(x * 100)}%. Keep this page open.` : 'Checking that it arrived whole.';
          } });
        } finally { busy = false; note.textContent = ''; }
        toast('Uploaded');
        await ctx.refresh();
      }, { onReload: ctx.refresh });
    } });
    const btn = button(label || (to.base_version ? 'Upload a new version' : `Upload ${to.what}`), { class: wanted ? 'primary' : '',
      'data-focus': `${piece.key}-upload`, 'aria-describedby': label ? undefined : `title-${piece.key}`,
      onclick: () => { if (btn.getAttribute('aria-disabled') !== 'true') input.click(); } });
    fill(el, btn, input, note, slot);
  }
  return { el, draw };
}
