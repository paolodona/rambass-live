// The editor's screen, three ways: the words alone, the look drawn live, and the video the gig plays.
import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import * as m from '../editors/lyrics-model.js';
import { lyricScreen, wallSong, videoOf } from '../editors/lyrics-screen.js';

const song = (video) => ({ ref: 'tutti-in-fila/09-manlio', title: 'Manlio', facts: { bpm: 60 }, on_click: {},
  pieces: [{ key: 'video', ...video }] });
const data = { count_in: 8, screen: { title: 'Manlio', width: 1280, height: 720, margin: 40, font_size: 60, card_font_size: 90, outline_width: 3, shadow: 2 }, images: [] };
const mp4 = { path: 'video/manlio.mp4', kind: 'video', sha256: 'abc', label: 'The video' };
const behind = 'The video was made before the last changes to the lyrics, so it needs making again.';
const drafts = () => { const kept = new Map(); return { get: (k) => kept.get(k), set: (k, v) => kept.set(k, v) }; };
const ctx = (now) => ({ drafts: drafts(), api: async () => now, refresh: async () => {} });
const button = (el, text) => el.querySelectorAll('button').find((b) => b.textContent === text);
const press = async (el, text) => { button(el, text).listeners.click[0](); await new Promise((done) => setTimeout(done)); };

test('the look is drawn from the lines as they are now, unsaved ones too', () => {
  const got = wallSong(song({}), data, [m.line('uno', 9000, 11000), m.line('senza tempo'), m.line('due', 12000)]);
  assert.deepEqual([got.ref, got.title, got.bpm, got.countIn], ['tutti-in-fila/09-manlio', 'Manlio', 60, 8]);
  assert.deepEqual(got.lines, [{ start: 9, end: 11, text: 'uno' }, { start: 12, end: 14, text: 'due' }]);
});

test('the video is the song\'s own, and what the song page says of it comes along', () => {
  const found = videoOf(song({ outputs: [{ ...mp4, path: 'video/manlio-draft.mp4' }, mp4], warnings: [behind] }));
  assert.equal(found.output.path, 'video/manlio.mp4');
  assert.deepEqual(found.warnings, [behind]);
  assert.equal(videoOf(song({ outputs: [] })).output, null);
});

test('it opens on the design, and remembers what somebody chose', async () => {
  installDom();
  const c = ctx(song({ outputs: [mp4], warnings: [] }));
  const first = lyricScreen(song({}), c, data);
  assert.equal(button(first.el, 'Design').attrs['aria-pressed'], 'true');
  assert.equal(first.el.querySelectorAll('canvas').length, 1);
  await press(first.el, 'Text');
  assert.equal(first.el.querySelectorAll('canvas').length, 0);
  assert.equal(lyricScreen(song({}), c, data).mode, 'text');
});

test('the video is asked for afresh, and says when it is behind', async () => {
  installDom();
  const screen = lyricScreen(song({ outputs: [] }), ctx(song({ outputs: [mp4], warnings: [behind] })), data);
  await press(screen.el, 'Video');
  const film = screen.el.querySelector('video');
  assert.match(film.attrs.src ?? film.src, /video%2Fmanlio\.mp4|video\/manlio\.mp4/);
  assert.match(screen.el.textContent, /before the last changes to the lyrics/);
});

test('with no video yet it says so and offers to make one', async () => {
  installDom();
  const screen = lyricScreen(song({ outputs: [] }), ctx(song({ outputs: [] })), data);
  await press(screen.el, 'Video');
  assert.equal(screen.el.querySelectorAll('video').length, 0);
  assert.match(screen.el.textContent, /No video yet/);
});
