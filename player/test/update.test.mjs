import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fetchSetup, install, look, newer, site, SITE } from '../lib/update.js';

const body = Buffer.alloc(300_000, 'player'); const sha256 = createHash('sha256').update(body).digest('hex');
const serve = async (say, file = body) => {
  const server = http.createServer((q, r) => {
    if (q.url === '/player.json') { if (!say) { r.statusCode = 404; r.end('{}'); } else r.end(JSON.stringify(say)); } else if (q.url === '/player/0.3.0') { r.statusCode = 302; r.setHeader('location', '/there'); r.end(); } else r.end(file);
  });
  await new Promise((done) => { server.listen(0, '127.0.0.1', done); });
  return { from: `http://127.0.0.1:${server.address().port}`, stop: () => { server.closeAllConnections(); server.close(); } };
};
const about = { version: '0.3.0', bytes: body.length, sha256 };
test('which is newer', () => {
  assert.ok(newer('0.2.10', '0.2.9')); assert.ok(newer('1.0.0', '0.9.9')); assert.ok(!newer('0.2.9', '0.2.9')); assert.ok(!newer('0.2.9', '0.2.10'));
});
test('it asks our site and nobody else', () => {
  assert.equal(site({}), SITE); assert.equal(site({ RAMBA_PLAYER_SITE: 'https://example.com' }), SITE); assert.equal(site({ RAMBA_PLAYER_SITE: 'http://127.0.0.1:80.example.com' }), SITE); assert.equal(site({ RAMBA_PLAYER_SITE: 'http://127.0.0.1:81' }), 'http://127.0.0.1:81');
});
test('looked at, downloaded and checked', async () => {
  const s = await serve(about); const dir = path.join(mkdtempSync(path.join(os.tmpdir(), 'ramba update ')), 'new'); const parts = [];
  try {
    const found = await look(s.from, '0.2.1'); assert.deepEqual(found, { ...about, newer: true }); assert.equal((await look(s.from, '0.3.0')).newer, false);
    const file = await fetchSetup(s.from, found, dir, (p) => parts.push(p)); assert.deepEqual(readFileSync(file), body); assert.equal(parts.at(-1), 1);
  } finally { s.stop(); }
});
test('damaged, short, too long, or no answer: nothing is left to run', async () => {
  const other = Buffer.from(body); other[7] ^= 1;
  for (const file of [other, body.subarray(5), Buffer.concat([body, body])]) {
    const s = await serve(about, file); const dir = path.join(mkdtempSync(path.join(os.tmpdir(), 'ramba update ')), 'new');
    try { await assert.rejects(fetchSetup(s.from, about, dir), /Nothing was changed/); assert.ok(!existsSync(dir)); } finally { s.stop(); }
  }
  await assert.rejects(look('http://127.0.0.1:1', '0.2.1'), /on the internet/);
  for (const [say, why] of [[null, /no player/], [{ ...about, version: '9; calc' }, /no sense/], [{ ...about, sha256: '' }, /no sense/]]) { const s = await serve(say); try { await assert.rejects(look(s.from, '0.2.1'), why); } finally { s.stop(); } }
});
test('a name with a quote in it stays a name', () => assert.match(install("C:\\O'Neil\\x.exe").at(-1), /'C:\\O''Neil\\x\.exe'/));
