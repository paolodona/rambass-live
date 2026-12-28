import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { follow } from '../lib/follow.js';
import { load, verify } from '../lib/library.js';

const sha = (b) => createHash('sha256').update(b).digest('hex');

/** A Drive folder as the site and Drive for desktop leave it, and an empty player. */
function rig() {
  const tmp = mkdtempSync(path.join(os.tmpdir(), 'ramba-follow-'));
  const dir = path.join(tmp, 'Rambass Live'); const shows = path.join(tmp, 'shows');
  mkdirSync(path.join(dir, 'Show'), { recursive: true }); mkdirSync(shows);
  const put = (place, text) => { mkdirSync(path.dirname(path.join(dir, place)), { recursive: true }); writeFileSync(path.join(dir, place), text); };
  /** The site publishes: songs as `{title: sound}`; `held` are not in Drive yet. */
  const publish = (version, sounds, { made = version, held = [] } = {}) => {
    const drive = []; const songs = [];
    for (const [i, [title, text]] of Object.entries(sounds).entries()) {
      const place = `Songs/${title}/Audio/base.wav`; if (!held.includes(title)) put(place, text);
      drive.push({ song: title, file: 'render/base.wav', path: held.includes(title) ? null : place, bytes: text.length, sha256: sha(text) });
      songs.push({ ref: `a/${title}`, title, silent: false, files: { backing: { path: `media/${i}-${title}/backing.wav`, bytes: text.length, sha256: sha(text) } } });
    }
    put('Show/gig.json', JSON.stringify({ format: 1, id: String(version).padStart(16, '0'), setlist: 'gig', name: 'G', made: `2026-12-28T10:00:0${made}+00:00`, songs, drive }));
  };
  return { dir, shows, publish, put };
}

test('the first show comes out of the folder, checked, with nothing downloaded by hand', async () => {
  const r = rig(); r.publish(1, { Uno: 'one', Due: 'two' });
  const got = await follow(r.dir, r.shows, null);
  assert.equal(got.state, 'new');
  assert.deepEqual(await verify(path.join(r.shows, got.show.id), got.show), []);
  assert.equal((await load(r.shows, got.show.id)).followed, true);
});

test('no list in the folder, nothing happens', async () => {
  const r = rig();
  assert.equal((await follow(r.dir, r.shows, null)).state, 'none');
});

test('only what changed is read from Drive, and the old show stays', async () => {
  const r = rig(); r.publish(1, { Uno: 'one', Due: 'two' });
  const first = (await follow(r.dir, r.shows, null)).show;
  r.publish(2, { Due: 'two', Uno: 'one, mixed again' });
  rmSync(path.join(r.dir, 'Songs/Due'), { recursive: true });   // unchanged: not needed from Drive
  const got = await follow(r.dir, r.shows, first);
  assert.equal(got.state, 'new');
  assert.equal(readFileSync(path.join(r.shows, got.show.id, 'media/1-Uno/backing.wav'), 'utf8'), 'one, mixed again');
  assert.deepEqual(await verify(path.join(r.shows, got.show.id), got.show), []);
  assert.ok(existsSync(path.join(r.shows, first.id)));
});

test('until every file is there, the show in use is left as it is', async () => {
  const r = rig(); r.publish(1, { Uno: 'one' });
  const first = (await follow(r.dir, r.shows, null)).show;
  r.publish(2, { Uno: 'one', Due: 'two' }, { held: ['Due'] });
  let got = await follow(r.dir, r.shows, first);
  assert.deepEqual([got.state, got.missing], ['waiting', ['Due: backing']]);
  r.publish(2, { Uno: 'one', Due: 'two' });
  r.put('Songs/Due/Audio/base.wav', 'tw');                       // half synced
  got = await follow(r.dir, r.shows, first);
  assert.equal(got.state, 'waiting');
  r.put('Songs/Due/Audio/base.wav', 'twX');                      // the right size, not the file
  got = await follow(r.dir, r.shows, first);
  assert.equal(got.state, 'waiting');
  assert.deepEqual(readdirSync(r.shows), [first.id]);
});

test('a list older than the show in use does not take it back', async () => {
  const r = rig(); r.publish(2, { Uno: 'new' });
  const current = (await follow(r.dir, r.shows, null)).show;
  r.publish(1, { Uno: 'old' });
  assert.equal((await follow(r.dir, r.shows, current)).state, 'same');
});

test('a damaged file of the show is put right from Drive', async () => {
  const r = rig(); r.publish(1, { Uno: 'one' });
  const show = (await follow(r.dir, r.shows, null)).show;
  const file = path.join(r.shows, show.id, 'media/0-Uno/backing.wav'); writeFileSync(file, 'onX');
  const got = await follow(r.dir, r.shows, show, { damaged: true });
  assert.equal(readFileSync(file, 'utf8'), 'one');
  assert.equal(got.show.id, show.id);
});

test('versions before the last one are cleared away', async () => {
  const r = rig(); let show = null;
  for (const v of [1, 2, 3]) { r.publish(v, { Uno: `take ${v}` }); show = (await follow(r.dir, r.shows, show)).show; }
  assert.deepEqual(readdirSync(r.shows).sort(), ['0000000000000002', '0000000000000003']);
});

test('the loudness measured stays while the sound is the same', async () => {
  const r = rig(); r.publish(1, { Uno: 'one', Due: 'two' });
  const first = (await follow(r.dir, r.shows, null)).show;
  writeFileSync(path.join(r.shows, first.id, 'levels.json'), '{"a/Uno":{"gain":-2}}');
  r.publish(2, { Due: 'two', Uno: 'one' });
  const second = (await follow(r.dir, r.shows, first)).show;
  assert.equal(readFileSync(path.join(r.shows, second.id, 'levels.json'), 'utf8'), '{"a/Uno":{"gain":-2}}');
  r.publish(3, { Due: 'two', Uno: 'louder' });
  const third = (await follow(r.dir, r.shows, second)).show;
  assert.ok(!existsSync(path.join(r.shows, third.id, 'levels.json')), 'one song changed: listen to all again');
});

test('a show starting in the middle of an update stops the update', async () => {
  const r = rig(); r.publish(1, { Uno: 'one' });
  const got = await follow(r.dir, r.shows, null, { stop: () => true });
  assert.equal(got.state, 'stopped');
  assert.deepEqual(readdirSync(r.shows), []);
});
