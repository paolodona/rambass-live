import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, renameSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { compare, find, root } from '../lib/drive.js';
import { filed } from '../lib/facts.js';

const folder = () => {
  const home = mkdtempSync(path.join(os.tmpdir(), 'ramba drive ')); const dir = path.join(home, 'My Drive', 'Rambass Live'); const song = path.join(dir, 'Songs', 'Album', '01 Uno', 'Audio'); mkdirSync(song, { recursive: true });
  const put = (name, text) => { writeFileSync(path.join(song, name), text); return { song: 'Uno', file: `render/${name}`, path: `Songs/Album/01 Uno/Audio/${name}`, bytes: text.length, sha256: createHash('sha256').update(text).digest('hex') }; };
  return { home, dir, song, put };
};
test('the folder is found by itself, by the folder around it, and never guessed', async () => {
  const { home, dir } = folder();
  assert.equal(await find('', home), dir); assert.equal(await root(path.dirname(dir)), dir); assert.equal(await root(dir), dir); assert.equal(await root(home), null);
});
test('complete, half there, changed, in the wrong folder, gone and never sent', async () => {
  const { dir, song, put } = folder(); const all = ['a', 'b', 'c', 'd', 'e'].map((n) => put(`${n}.wav`, `sound ${n}`));
  assert.deepEqual((await compare(dir, all)).map((x) => x.state), ['ok', 'ok', 'ok', 'ok', 'ok']);
  writeFileSync(path.join(song, 'b.wav'), 'sou'); writeFileSync(path.join(song, 'c.wav'), 'SOUND c');
  mkdirSync(path.join(dir, 'Inbox')); renameSync(path.join(song, 'd.wav'), path.join(dir, 'Inbox', 'd.wav')); renameSync(path.join(song, 'e.wav'), path.join(song, 'old e.wav'));
  const got = await compare(dir, [...all, { song: 'Uno', file: 'lyrics.srt', path: null, bytes: 1, sha256: '' }, { ...all[0], path: '../../x' }]);
  assert.deepEqual(got.map((x) => x.state), ['ok', 'other', 'other', 'moved', 'missing', 'unsent', 'unsent']); assert.equal(got[3].found, 'Inbox/d.wav');
  const said = filed({ count: 5, damaged: [], drive: true, folder: dir, list: got }); assert.deepEqual(said.map((l) => [l.id, l.level]), [['files', 'ok'], ['drive-missing', 'stop'], ['drive-moved', 'stop'], ['drive-other', 'stop'], ['drive-unsent', 'stop']]);
  assert.match(said[2].text, /Inbox\/d\.wav, and belongs in Songs/);
});
test('closed for the gig: it counts when it was right before, and only then', () => {
  const level = (more) => filed({ count: 5, damaged: [], drive: true, ...more }).map((l) => l.level);
  assert.deepEqual(level({}), ['ok', 'stop']); assert.deepEqual(level({ before: 'Monday' }), ['ok', 'ok']);
  assert.deepEqual(level({ drive: null }), ['ok', 'look']); assert.deepEqual(level({ drive: undefined }), ['ok', 'look']); assert.deepEqual(level({ damaged: ['x is damaged.'], drive: null }), ['stop', 'look']);
});
