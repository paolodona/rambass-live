import test from 'node:test';
import assert from 'node:assert/strict';
import { api, ApiError, takeReturn, fileUrl, piecePath, rawFetch } from '../api.js';
import { preparePreview } from '../lib/player.js';

function stub(answers, { pathname = '/', hash = '' } = {}) {
  const calls = []; const went = []; const kept = new Map();
  globalThis.location = { pathname, hash, assign: (u) => went.push(u) };
  globalThis.sessionStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v), removeItem: (k) => kept.delete(k) };
  const queue = [...answers];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    const next = queue.length > 1 ? queue.shift() : queue[0];
    if (next instanceof Error) throw next;
    return new Response(next[1] === undefined ? null : JSON.stringify(next[1]), { status: next[0], headers: { 'content-type': 'application/json' } });
  };
  return { calls, went };
}

test('sends JSON with the session', async () => {
  const { calls } = stub([[200, { ok: 1 }]]);
  assert.deepEqual(await api('/x', { method: 'PATCH', json: { a: 1 } }), { ok: 1 });
  assert.equal(calls[0].url, '/api/v1/x');
  assert.equal(calls[0].init.credentials, 'same-origin');
  assert.equal(calls[0].init.body, '{"a":1}');
});

test('a 401 goes to sign-in, remembers the page, and never settles', async () => {
  const { went } = stub([[401, { error: 'signed_out' }]], { hash: '#/song/a/b' });
  let settled = false;
  api('/set').then(() => { settled = true; }, () => { settled = true; });
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(went, ['/signin.html']);
  assert.equal(settled, false);
  assert.equal(takeReturn(), '#/song/a/b');
  assert.equal(takeReturn(), '', 'only once');
});

test('a way back that is not one of our pages is ignored', () => {
  stub([[200, {}]]);
  sessionStorage.setItem('live.return', 'https://evil.example.com');
  assert.equal(takeReturn(), '');
});

test('a 409 carries who was first', async () => {
  stub([[409, { error: 'conflict', author: 'Luca', current: 'v2', message: 'm' }]]);
  await assert.rejects(api('/x', { method: 'PUT' }), (e) => e instanceof ApiError && e.conflict && e.author === 'Luca' && e.current === 'v2');
});

test('a 409 that is a plain refusal is not told as somebody being first', async () => {
  stub([[409, { error: 'not_ready', message: 'This piece is not finished yet.' }]]);
  await assert.rejects(api('/x', { method: 'PUT' }), (e) => !e.conflict && e.message === 'This piece is not finished yet.');
});

test('no signal is a sentence, not a TypeError', async () => {
  stub([new TypeError('Failed to fetch')]);
  await assert.rejects(api('/x'), (e) => e.offline && /Nothing was saved/.test(e.message));
});

test('a proxy error page still gives a sentence', async () => {
  stub([[502, 'x']]);
  globalThis.fetch = async () => new Response('<html>', { status: 502, headers: { 'content-type': 'text/html' } });
  await assert.rejects(rawFetch('/x').then(() => api('/x')), (e) => e.status === 502 && /Try again/.test(e.message));
});

test('addresses are escaped', () => {
  assert.equal(fileUrl('a/b', 'midi/x&y.mid'), '/api/v1/songs/a/b/file?path=midi%2Fx%26y.mid');
  assert.equal(piecePath('a/b c', 'lyrics', 'claim'), '/songs/a/b%20c/pieces/lyrics/claim');
});

test('a preview being made is waited for; a refusal is told', async () => {
  let waits = 0;
  const { calls } = stub([[202, { status: 'preparing' }], [202, { status: 'preparing' }], [206]]);
  assert.equal(await preparePreview('/api/v1/songs/a/b/preview?path=x', { onWait: () => { waits += 1; }, delay: 1 }), true);
  assert.equal(waits, 2);
  assert.equal(calls[0].init.headers.Range, 'bytes=0-1');
  stub([[404, { error: 'not_found', message: 'That file is gone.' }]]);
  await assert.rejects(preparePreview('/api/v1/x', { delay: 1 }), /That file is gone/);
  stub([[202, {}]]);
  await assert.rejects(preparePreview('/api/v1/x', { delay: 0, tries: 3 }), /very long/);
  assert.equal(await preparePreview('/api/v1/x', { delay: 0, alive: () => false }), false, 'stops when the page has gone');
});
