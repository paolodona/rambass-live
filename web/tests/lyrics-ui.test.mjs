import test from 'node:test';
import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import * as m from '../editors/lyrics-model.js';
import { firstMode, savePlan, timingOf } from '../editors/lyrics-editor.js';
import { soundLine } from '../editors/lyrics-soundpanel.js';
import { decode } from '../editors/lyrics-words.js';
import { sound } from '../editors/lyrics-sound.js';
import { action, render } from '../cards/lyrics.js';
import { render as video } from '../cards/video.js';
import { h } from '../lib/dom.js';

const line = (text, start = null, end = null) => m.line(text, start, end);
const data = { version: null, broken: '', waiting: [] };

test('it opens where the work is', () => {
  assert.equal(firstMode([]), 'words');
  assert.equal(firstMode([line('a', 1, 2), line('b')]), 'tap');
  assert.equal(firstMode([line('a', 1, 2)]), 'words');
});

test('saving half-timed lines keeps the words of the rest, and never writes over times with nothing', () => {
  const half = savePlan([line('uno', 1000, 2000), line('due')], data);
  assert.deepEqual([half.cues.length, half.left, half.words], [1, 1, 'uno\ndue']);
  assert.equal(savePlan([line('uno')], data).cues, null);
  assert.equal(savePlan([line('uno')], { ...data, version: 'x' }).stop, 'untimed');
  assert.equal(savePlan([], data).stop, 'empty');
  assert.deepEqual(savePlan([line('uno'), line('due', 1000, 2000)], data).holes, [0]);
  assert.equal(savePlan([line('uno', 1000, 2000)], data).words, null, 'all timed and nothing was waiting: lyrics.txt stays as it is');
});

test('a count-in that was put right is a change of its own', () => {
  const on = { path: 'source/a.wav', bar1: 1.5, count_in: 6 };
  assert.notEqual(timingOf(on), timingOf({ ...on, count_in: 8 }));
  assert.equal(timingOf(on), timingOf({ count_in: 6.0001, bar1: 1.5, path: 'source/a.wav' }));
  assert.equal(timingOf({ path: 'x' }), timingOf({ path: 'x', bar1: null, count_in: null }));
  assert.equal(timingOf(null), '');
});

test('a song can be said to have no words, and to have some after all', async () => {
  installDom();
  const page = createState().page('tutti-in-fila/09-manlio');
  const sent = []; const ctx = { api: async (...a) => { sent.push(a); return {}; }, refresh: async () => {}, drafts: { get() {} } };
  const press = async (song, piece) => {
    const el = h('div'); render(el, { key: 'lyrics', outputs: [], ...piece }, song, ctx);
    const btn = el.querySelectorAll('button').find((b) => b.attrs['data-focus'] === 'lyrics-none');
    await btn.listeners.click[0]({}); return btn.textContent;
  };
  assert.equal(await press(page, { state: 'missing' }), 'This song has no words');
  assert.equal(await press({ ...page, no_words: true, title_only: true }, { state: 'needs_listen' }), 'It has words after all');
  assert.deepEqual(sent.map(([, o]) => [o.method, o.json.no_words]), [['PUT', true], ['PUT', false]]);
  const el = h('div'); video(el, { key: 'video', state: 'missing', outputs: [] }, { ...page, title_only: true }, { ...ctx, api: async () => null });
  assert.doesNotMatch(el.textContent, /Write and time all the lyrics first/);
});

test('the screen says what is being heard and how far to trust it', () => {
  const app = (item, bar1 = 0, how = 'guess', measured = false) => ({ snd: { item }, sounds: [item], isMeasured: () => measured, bar1: () => bar1, data: { recording: { how } } });
  const vocals = { label: 'Vocals', clock: 'recording' };
  assert.match(soundLine(app({ label: 'Backing track', isBase: true, clock: 'base' })), /after the count-in/);
  assert.match(soundLine(app(vocals)), /guess.*may have to move/);
  assert.match(soundLine(app(vocals, 3.2)), /bar 1 at 0:03\.20\. No backing/);
  assert.match(soundLine(app(vocals, 0, 'measured', true)), /bar by bar/);
});

test('a file from an old Windows program keeps its accents', () => {
  assert.equal(decode(new Uint8Array([0x70, 0x65, 0x72, 0x63, 0x68, 0xe9]).buffer), 'perch\u00e9');
  assert.equal(decode(new TextEncoder().encode('perch\u00e9').buffer), 'perch\u00e9');
});

test('a sound that starts after the count-in waits at the top, and is not mistaken for its own first moment', () => {
  installDom();
  const snd = sound('a/b');
  snd.choose({ path: 'render/x.wav', sha256: '1' }, [[0, 4]]);
  assert.equal(snd.start(), 4);
  snd.seek(0); assert.equal(snd.now(), 0);
  snd.seek(9.5); assert.equal(snd.now(), 9.5);
  // Another sound with another clock stays at the same moment of the show.
  snd.choose({ path: 'stems/vocals.wav', sha256: '2' }, [[3, 4]]);
  assert.equal(snd.now(), 9.5); assert.equal(snd.start(), 1);
});

test('the card leads into the editor while there is work, and not once it is done', () => {
  const song = createState().page('tutti-in-fila/09-manlio');
  assert.equal(action({ key: 'lyrics', state: 'missing' }, song, {}).label, 'Type or paste the words');
  assert.equal(action({ key: 'lyrics', state: 'in_progress' }, song, {}).label, 'Go on with the lyrics');
  assert.equal(action({ key: 'lyrics', state: 'needs_listen' }, song, {}), null);
});

test('the editor never writes markup or inline styles, and fetches nothing from outside', async () => {
  const root = new URL('../editors/', import.meta.url);
  for (const f of await readdir(root)) {
    if (!/^lyrics.*\.(js|css)$/.test(f)) continue;
    const text = await readFile(new URL(f, root), 'utf8');
    assert.doesNotMatch(text, /innerHTML|insertAdjacentHTML|outerHTML|document\.write|https?:\/\//, f);
    assert.doesNotMatch(text, /[{,]\s*style:/, f);
  }
});
