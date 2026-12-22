import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { installDom } from './dom-stub.mjs';
import { Sha256 } from '../lib/sha256.js';
import { sendFile, targetFor, uploader } from '../lib/upload.js';

const sha = (b) => createHash('sha256').update(b).digest('hex');
const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const song = { ref: 'covers/01-cover' };

test('sha256 agrees with node, whole or in parts, at every awkward length', () => {
  for (const n of [0, 1, 55, 56, 63, 64, 65, 119, 128, 1000, 100_003]) {
    const data = randomBytes(n);
    const parts = new Sha256();
    for (let i = 0; i < n; i += 37) parts.update(data.subarray(i, i + 37));
    assert.equal(new Sha256().update(data).hex(), sha(data), `whole ${n}`);
    assert.equal(parts.hex(), sha(data), `parts ${n}`);
  }
});

function server({ failOnce = -1, chunk = 4 } = {}) {
  const got = { chunks: [], calls: [] };
  let failed = false;
  globalThis.fetch = async (url, init = {}) => {
    got.calls.push(`${init.method} ${url}`);
    if (url.endsWith('/uploads')) { got.create = JSON.parse(init.body); return json(201, { id: 'u1', chunk_size: chunk, received: [] }); }
    const n = /chunks\/(\d+)$/.exec(url);
    if (n) {
      if (Number(n[1]) === failOnce && !failed) { failed = true; throw new TypeError('network'); }
      got.chunks[n[1]] = Buffer.from(await init.body.arrayBuffer()); return json(200, {});
    }
    got.finish = JSON.parse(init.body); return json(200, { sha256: got.finish.sha256 });
  };
  return got;
}
test('the recording can be sent from any place that needs it, first or again', async () => {
  installDom();
  const { recordingUpload } = await import('../lib/recording.js');
  const { h } = await import('../lib/dom.js');
  const place = { path: 'source/cover', accept: ['.wav', '.mp3'], base_version: null, what: 'the original recording' };
  const host = h('div'); const ctx = { refresh: async () => {} };
  assert.equal(recordingUpload(host, { ...song, recording: place }, ctx).querySelector('button').textContent, 'Upload the original recording');
  assert.equal(recordingUpload(host, { ...song, recording: { ...place, base_version: 'v' } }, ctx).querySelector('button').textContent, 'Upload a new version of the recording');
  assert.equal(recordingUpload(host, { ...song, recording: null }, ctx).querySelector('button'), null);
});

const TO = { path: 'render/cover.wav', accept: ['.wav'], base_version: 'v1', what: 'the backing track' };

test('a file goes up in parts, a dropped part is sent again, and progress ends at 1', async () => {
  const got = server({ failOnce: 1 });
  const body = Buffer.from('0123456789');
  const seen = [];
  await sendFile(song.ref, TO, new File([body], 'My mix.wav'), { onProgress: (x) => seen.push(x), pause: 0 });
  assert.deepEqual(got.create, { path: 'render/cover.wav', size: 10, base_version: 'v1', note: 'Uploaded as My mix.wav' });
  assert.equal(Buffer.concat(got.chunks).toString(), '0123456789');
  assert.equal(got.finish.sha256, sha(body));
  assert.equal(seen.at(-1), 1);
});

test('the wrong kind of file and an empty one are refused before anything is sent', async () => {
  const got = server();
  await assert.rejects(sendFile(song.ref, TO, new File(['x'], 'mix.mp3')), /\.wav/);
  await assert.rejects(sendFile(song.ref, TO, new File([], 'mix.wav')), /empty/);
  assert.equal(got.calls.length, 0);
});

test('a place without an ending takes the ending of the file', () => {
  assert.equal(targetFor({ path: 'source/cover', accept: ['.mp3', '.wav'] }, 'Song.MP3'), 'source/cover.mp3');
  assert.equal(targetFor(TO, 'Whatever.WAV'), 'render/cover.wav');
});

test('a card without a place to send to has no upload button; one that lacks its file leads with it', () => {
  installDom();
  const ctx = { refresh: async () => {} };
  const box = uploader();
  box.draw({ key: 'facts', state: 'missing', upload: null }, song, ctx);
  assert.equal(box.el.querySelectorAll('button').length, 0);
  box.draw({ key: 'backing', state: 'missing', upload: { ...TO, base_version: null } }, song, ctx);
  assert.match(box.el.querySelector('button').textContent, /Upload the backing track/);
  box.draw({ key: 'backing', state: 'needs_listen', upload: TO }, song, ctx);
  assert.match(box.el.querySelector('button').textContent, /Upload a new version/);
});
