import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { appendFileSync, copyFileSync, mkdtempSync, readFileSync, readdirSync, truncateSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { check, list, load, safe, take, verify } from '../lib/library.js';
import { read, write } from '../lib/state.js';

const here = path.resolve(import.meta.dirname, '..', '..');
const tmp = mkdtempSync(path.join(os.tmpdir(), 'ramba-'));
const gig = path.join(tmp, 'gig.rambashow'); const shows = path.join(tmp, 'shows');
execFileSync(process.env.PYTHON || 'python3', [path.join(import.meta.dirname, 'make_show.py'), gig, path.join(here, 'src')]);

test('a show from the site is unpacked, checked, and found again', async () => {
  let last = 0;
  const show = await take(gig, shows, (p) => { assert.ok(p >= last && p <= 1); last = p; });
  assert.equal(show.songs.length, 4); assert.ok(last > 0.9);
  assert.deepEqual(await verify(path.join(shows, show.id), show), []);
  assert.deepEqual((await list(shows)).map((s) => [s.name, s.songs]), [['The test show', 4]]);
  assert.equal((await load(shows, show.id)).id, show.id);
  assert.deepEqual(readdirSync(shows), [show.id], 'nothing half done is left lying about');
});

test('a file that went bad on this disk is named, and opening the show again puts it right', async () => {
  const show = await load(shows, '0123456789abcdef'); const folder = path.join(shows, show.id);
  const file = path.join(folder, 'media', '01-x', 'backing.wav');
  const bytes = readFileSync(file); bytes[5000] ^= 1; writeFileSync(file, bytes);
  assert.deepEqual(await verify(folder, show), ['media/01-x/backing.wav is damaged.']);
  await take(gig, shows);
  assert.deepEqual(await verify(folder, show), []);
});

test('a download that stopped half way, or was damaged, changes nothing here', async () => {
  const half = path.join(tmp, 'half.rambashow'); copyFileSync(gig, half); truncateSync(half, 500_000);
  await assert.rejects(take(half, shows), /Download it again/);
  const hurt = path.join(tmp, 'hurt.rambashow'); const b = readFileSync(gig); b[900_000] ^= 1; writeFileSync(hurt, b);
  await assert.rejects(take(hurt, path.join(tmp, 'other')), /damaged on the way/);
  assert.deepEqual(await list(path.join(tmp, 'other')), []);
  appendFileSync(path.join(tmp, 'x'), 'hello'); await assert.rejects(take(path.join(tmp, 'x'), shows));
  assert.equal((await list(shows)).length, 1);
});

test('nothing in a file can be written outside the folder of the shows', () => {
  for (const name of ['../x', 'a/../../x', '/etc/x', 'C:/x', 'a\\b', 'a//b', 'media/x.', '']) assert.equal(safe(name), false, name);
  assert.ok(safe('media/01-manlio/backing.wav'));
  assert.throws(() => check({ format: 2 }), /newer than this player/);
  assert.throws(() => check({ format: 1, id: '..', songs: [1] }));
});

test('a damaged settings file is as good as none', () => {
  const file = path.join(tmp, 'deep', 's.json'); write(file, { a: 1 }, { sure: true }); assert.deepEqual(read(file), { a: 1 });
  writeFileSync(file, '{"a":'); assert.deepEqual(read(file, { b: 2 }), { b: 2 });
});
