import test from 'node:test';
import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import * as m from '../editors/lyrics-model.js';
import { firstMode, savePlan, timingOf } from '../editors/lyrics-editor.js';
import { soundLine } from '../editors/lyrics-soundpanel.js';
import { decode } from '../editors/lyrics-words.js';
import { sound, choices, defaultSound } from '../editors/lyrics-sound.js';
import { lyricList } from '../editors/lyrics-list.js';
import * as card from '../cards/lyrics.js';
import { editor, render } from '../cards/lyrics.js';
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

test('the card always leads into the editor', () => {
  const song = createState().page('tutti-in-fila/09-manlio');
  const label = (state) => editor({ key: 'lyrics', state }, song, {}).label;
  assert.equal(label('missing'), 'Type or paste the words');
  assert.equal(label('in_progress'), 'Go on with the lyrics');
  assert.equal(label('needs_listen'), 'Edit lyrics');
  assert.equal(label('approved'), 'Edit lyrics');
  assert.equal(editor({ key: 'lyrics', state: 'approved' }, song, { drafts: { get: () => ({}) } }).label, 'Go on editing');
  assert.equal(card.action, undefined);
});

test('the card is the words to read, and nothing to play', async () => {
  installDom();
  const song = createState().page('tutti-in-fila/09-manlio');
  const ctx = { drafts: { get() {} }, api: async () => ({ cues: [{ start: 1, end: 2, text: 'uno' }, { start: 2.1, end: 3, text: 'due' }], waiting: ['tre'] }) };
  const el = h('div');
  render(el, { key: 'lyrics', state: 'needs_listen', outputs: [{ label: 'Lyrics', path: 'lyrics.srt', kind: 'text' }] }, song, ctx);
  await new Promise((done) => setTimeout(done));
  assert.equal(el.querySelector('pre').textContent, 'uno\ndue\ntre');
  for (const tag of ['audio', 'video', 'select', 'details', 'button']) assert.equal(el.querySelectorAll(tag).length, 0, tag);
});

test('the editor listens to the whole recording on the click before anything else', () => {
  const out = (path, label) => ({ path, label, kind: 'audio' });
  const song = { on_click: { path: 'practice/original-aligned.wav' }, pieces: [
    { key: 'lyrics', outputs: [out('practice/original-aligned.wav', 'Original'), out('stems/vocals.wav', 'Vocals')] },
    { key: 'backing', outputs: [out('render/base.wav', 'Backing track'), out('source/a.wav', 'Recording'), out('practice/drums-aligned.wav', 'Drums')] },
  ] };
  assert.deepEqual(choices(song).map((c) => [c.path, c.clock]), [['practice/original-aligned.wav', 'base'],
    ['render/base.wav', 'base'], ['stems/vocals.wav', 'recording']]);
  assert.equal(defaultSound(song, choices(song)).path, 'practice/original-aligned.wav');
  // Behind or missing: nothing is picked for you, and the stale file is not offered at all.
  const behind = { ...song, on_click: { path: null, why: 'Not lined up.' } };
  assert.equal(defaultSound(behind, choices(behind)), null);
  assert.ok(!choices(behind).some((c) => c.path === 'practice/original-aligned.wav'));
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

const listOf = (...cues) => {
  installDom();
  const did = [];
  const app = {
    cues, mode: 'words', chosen: null, cursor: 0, problems: new Map(),
    index: (id) => app.cues.findIndex((c) => c.id === id),
    change(next) { app.cues = next; list.paint(); },
    choose: (id) => did.push(['choose', id]), hear: (ms) => did.push(['hear', ms]), say() {}, settle() {},
  };
  const list = lyricList(app);
  list.paint();
  return { app, list, did };
};
const byClass = (el, name) => el.all().find((n) => n.attrs?.class?.split(' ').includes(name) || n.className?.split(' ').includes(name));
const names = (el) => el.querySelectorAll('button').map((b) => b.attrs['aria-label']);

test('every line has play before the words and earlier and later at the end, without being pressed', () => {
  const { list } = listOf(line('uno', 1000, 2000), line('due', 3000, 4000));
  const row = list.el.children[1];
  const [time, play, area] = byClass(row, 'ly-line').childNodes;
  assert.equal(time.tag, 'input', 'the time can be typed');
  assert.deepEqual(names(play), ['Play line 2']);
  assert.equal(area.tag, 'textarea');
  assert.deepEqual(names(byClass(row, 'ly-nudge')), ['Move line 2 a little earlier', 'Move line 2 a little later']);
  assert.deepEqual(names(byClass(row, 'ly-more')), ['Split line 2', 'Add a line below line 2', 'Remove line 2'], 'the last line has nothing to join');
  assert.deepEqual(names(byClass(list.el.children[0], 'ly-more')), ['Split line 1', 'Join line 1 to the next one', 'Add a line below line 1', 'Remove line 1']);
});

test('a line with no time keeps the places empty, so the words stay in one column', () => {
  const { list } = listOf(line('uno'));
  const row = list.el.children[0];
  assert.equal(byClass(row, 'ly-line').childNodes.length, 5);
  assert.deepEqual(names(byClass(row, 'ly-play-at')), []);
  assert.deepEqual(names(byClass(row, 'ly-nudge')), []);
});

test('moving a line that was not chosen moves it and plays it', () => {
  const { app, list, did } = listOf(line('uno', 1000, 2000), line('due', 3000, 4000));
  const later = byClass(list.el.children[1], 'ly-nudge').querySelectorAll('button')[1];
  later.listeners.click[0]();
  later.listeners.click[0]();
  assert.equal(app.cues[1].start, 3200);
  assert.deepEqual(did, [['hear', 3100], ['hear', 3200]]);
});

test('a time typed on a line takes the line there, and an empty stretch is said', () => {
  const { app, list, did } = listOf(line('uno', 1000, 2000), line('due', 3000, 3100), line('tre', 30000, 31000));
  const row = list.el.children[1];
  assert.match(byClass(row, 'ly-gap').textContent, /26\.9 s with no words.*0:30/);
  const when = byClass(row, 'ly-line').childNodes[0];
  when.value = '0:12';
  when.listeners.change[0]();
  assert.deepEqual([app.cues[1].start, app.cues[1].end], [12000, 13000]);
  assert.deepEqual(did, [['hear', 12000]]);
  when.value = 'soon';
  when.listeners.change[0]();
  assert.equal(app.cues[1].start, 12000);
  assert.equal(when.value, '0:12.00');
});

test('lines and preview share a wide screen half and half', async () => {
  const css = await readFile(new URL('../editors/lyrics.css', import.meta.url), 'utf8');
  assert.match(css, /\.ly-body \{ display: grid; grid-template-columns: minmax\(22rem, 1fr\) 1fr;/);
});
