// The pages on made-up data: `node web/tests/dev-server.mjs [port]`. Development only.
// POST /__dev {"conflict": true} makes the next save a 409; {"signedOut": true} makes all a 401.
import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createState, me, drive, inbox, history, SRT, midi, wav } from './dev-fixtures.mjs';

const WEB = fileURLToPath(new URL('../', import.meta.url));
const TYPES = { js: 'text/javascript', css: 'text/css', html: 'text/html; charset=utf-8', svg: 'image/svg+xml', json: 'application/json', woff2: 'font/woff2' };

export function devServer() {
  const state = createState();
  const dev = { conflict: false, signedOut: false, preparing: 1 };
  const asked = new Map();
  const audio = wav();
  let ids = 100;
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://x');
    const path = url.pathname;
    const send = (status, data, type = 'application/json') => { res.writeHead(status, { 'content-type': type,
      'content-security-policy': "default-src 'self'" }); res.end(typeof data === 'string' || Buffer.isBuffer(data) ? data : JSON.stringify(data)); };
    const bytes = (data, type) => {
      const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || '');
      if (!m) { res.writeHead(200, { 'content-type': type, 'accept-ranges': 'bytes', 'content-length': data.length }); return res.end(data); }
      const from = Number(m[1]); const to = Math.min(m[2] ? Number(m[2]) : data.length - 1, data.length - 1);
      res.writeHead(206, { 'content-type': type, 'accept-ranges': 'bytes', 'content-range': `bytes ${from}-${to}/${data.length}`, 'content-length': to - from + 1 });
      return res.end(data.subarray(from, to + 1));
    };
    const chunks = []; for await (const c of req) chunks.push(c);
    let body = {}; try { body = JSON.parse(Buffer.concat(chunks).toString() || '{}'); } catch { /* bytes */ }
    if (path === '/__dev') { Object.assign(dev, body); return send(200, dev); }
    try {
      if (path === '/') return send(200, await readFile(`${WEB}index.html`), TYPES.html);
      if (path === '/signin.html') return send(200, await readFile(`${WEB}signin.html`), TYPES.html);
      if (path.startsWith('/web/') && !path.includes('..')) return send(200, await readFile(WEB + path.slice(5)), TYPES[path.split('.').pop()] || 'text/plain');
    } catch { return send(404, { error: 'not_found', message: 'Not found.' }); }
    const p = path.replace('/api/v1', '').split('/').filter(Boolean).map(decodeURIComponent);
    if (dev.signedOut) return send(401, { error: 'signed_out', message: 'Sign in again.' });
    if (req.method !== 'GET' && dev.conflict) { dev.conflict = false; return send(409, { error: 'conflict', message: 'Changed since you opened it.', current: 'v9', author: 'Luca' }); }
    if (p[0] === 'me') return send(200, me);
    if (p[0] === 'set') return send(200, state.set());
    if (p[0] === 'auth') return send(200, {});
    if (p[0] === 'comments') { for (const o of state.overlay.values()) for (const k of Object.keys(o.comments)) o.comments[k] = o.comments[k].filter((c) => String(c.id) !== p[1]); return send(200, {}); }
    if (p[0] === 'drive') {
      if (p.length === 1) return send(200, drive);
      if (p[1] === 'inbox' && p.length === 2) return send(200, inbox);
      if (p[1] === 'connect') return send(200, { url: 'https://accounts.google.com/' });
      if (p[1] === 'selftest') return send(200, { ok: body.phase !== 'check', steps: [{ key: 'w', title: 'Write a file', ok: true, detail: '' }, { key: 'r', title: 'See a file somebody added', ok: false, detail: 'No file yet.' }], todo: ['Put any small file in Inbox, then press Check the result.'] });
      return send(202, {});
    }
    if (p[0] === 'show') {
      const songs = state.rows.map((r) => { const stops = r.pieces.filter((x) => ['backing', 'count_in', 'video'].includes(x.key) && x.state === 'missing').map((x) => ({ piece: x.key, title: x.key.replace('_', '-'), next_action: 'Make it.' }));
        return { ref: r.ref, title: r.title, position: r.position, seconds: r.minutes ? r.minutes * 60 : null, measured: true, stops, waits: r.pieces.filter((x) => x.state === 'needs_listen').map((x) => ({ piece: x.key, title: x.key })), problem: '' }; });
      return send(200, { title: 'The show', chosen: 'a', setlists: [{ id: 'a', name: 'September' }, { id: 'b', name: 'Last gig', played: true }], songs, unknown: [], cut: [], seconds: 3600, export: { bytes: 2.1e9 } });
    }
    const ref = `${p[1]}/${p[2]}`; const page = p[0] === 'songs' && state.page(ref);
    if (!page) return send(404, { error: 'not_found', message: 'That song is not here.' });
    const o = state.overlay.get(ref); const row = state.rows.find((r) => r.ref === ref);
    if (!p[3]) return send(200, page);
    const file = url.searchParams.get('path') || '';
    if (p[3] === 'preview') {
      const n = asked.get(ref + file) || 0; asked.set(ref + file, n + 1);
      return n < dev.preparing ? send(202, { status: 'preparing' }) : bytes(audio, 'audio/wav');
    }
    if (p[3] === 'file') {
      if (/\.srt$/.test(file)) return send(200, SRT, 'text/plain; charset=utf-8');
      if (/\.mid$/.test(file)) return bytes(Buffer.from(midi({ bars: 78, patches: file.includes('gx100') })), 'audio/midi');
      if (/\.md$/.test(file)) return send(200, '# Review\n\n- bar 9: crash missing', 'text/plain');
      return send(404, { error: 'not_found', message: 'Not here.' });
    }
    if (p[3] === 'facts') { const { base_version, ...facts } = body; if (base_version !== o.version) return send(409, { error: 'conflict', author: 'Luca', current: o.version }); Object.assign(o.facts, facts); o.version = `v${ids += 1}`; return send(200, { version: o.version }); }
    if (p[3] === 'jobs' && req.method === 'GET') return send(200, { jobs: [], worker: { online: true }, kinds: Object.fromEntries(['stems', 'drums_transcribe', 'drums_render', 'drums_build', 'count_in', 'video', 'title_card', 'reaper_project', 'pedal_midi', 'align_fit', 'align_warp', 'drums_place', 'lyrics_draft'].map((k) => [k, { title: k, where: 'server', can: true, why: '' }])) });
    if (p[3] === 'arrangement') return send(200, { recording: null, tempo_changes: [] });
    if (p[3] === 'peaks') {
      const values = Int8Array.from({ length: 2 * 50 * 320 }, (_, i) => (i % 2 ? 1 : -1) * (20 + ((i * 37) % 90)));
      return send(200, { rate: 50, seconds: 320, peaks: Buffer.from(values.buffer).toString('base64') });
    }
    if (p[3] === 'history') return send(200, { versions: history });
    if (p[3] === 'restore') return send(200, {});
    const piece = row.pieces.find((x) => x.key === p[4]);
    if (p[5] === 'approval') { piece.state = req.method === 'PUT' ? 'approved' : piece.key === 'rehearsed' ? 'missing' : 'needs_listen'; piece.check_again = false; row.approved = row.pieces.filter((x) => x.state === 'approved').length; }
    if (p[5] === 'claim') piece.claimed_by = req.method === 'PUT' ? me.name : null;
    if (p[5] === 'comments') (o.comments[p[4]] ||= [...(page.pieces.find((x) => x.key === p[4]).comments)]).push({ id: ids += 1, piece: p[4], text: body.text, author: me.name, mine: true, created_at: new Date().toISOString() });
    return send(200, {});
  });
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const port = Number(process.argv[2] || 8765);
  devServer().listen(port, '127.0.0.1', () => console.log(`http://127.0.0.1:${port}/`));
}
