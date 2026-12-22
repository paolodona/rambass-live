import test from 'node:test';
import assert from 'node:assert/strict';
import { countInSeconds, barToShow, clockOf, lyricClock, cueOffset, rulerBar, clock } from '../lib/clock.js';
import { parseSrt, parseBars, parseLyrics, cueAt } from '../lib/cues.js';
import { outline } from '../lib/midi.js';
import { setSummary, shown, rowLine, todoFilters, filterTodo, person, isMe, when, STATES } from '../lib/state.js';
import { parseRoute, songHref } from '../lib/route.js';
import { toForm, check, changes } from '../lib/facts.js';
import { leadOutputs, songMedia } from '../lib/outputs.js';
import { guessFolder } from '../screens/drive.js';
import { createState, SRT, midi } from './dev-fixtures.mjs';

const MANLIO = { bpm: 60, time_signature: '4/4', count_in_bars: 2, bars: 78 };

test('the count-in is counted in quarter-note BPM, like Reaper', () => {
  assert.equal(countInSeconds(MANLIO), 8);
  assert.ok(Math.abs(countInSeconds({ bpm: 100, time_signature: '6/8', count_in_bars: 1 }) - 1.8) < 1e-9);
  assert.equal(countInSeconds({ bpm: 0, count_in_bars: 2 }), 0);
});

test('a cue is due one count-in earlier on the backing track than in the video', () => {
  const lyrics = lyricClock('lyrics.srt');
  assert.equal(cueOffset(lyrics, clockOf('render/manlio.wav', 'backing'), MANLIO), 8);
  assert.equal(cueOffset(lyrics, clockOf('video/manlio.mp4'), MANLIO), 0);
  assert.equal(cueOffset(lyrics, clockOf('render/sticks.wav', 'count_in'), MANLIO), 0);
  assert.equal(cueOffset(lyrics, clockOf('qa/candidate.wav', 'drums'), MANLIO), 8);
});

test('an album recording lines up with a draft written from it, and with nothing else', () => {
  assert.equal(cueOffset(lyricClock('lyrics.draft.srt'), clockOf('stems/vocals.wav', 'lyrics'), MANLIO), 0);
  assert.equal(cueOffset(lyricClock('lyrics.srt'), clockOf('source/a.wav', 'backing'), MANLIO), null);
  assert.equal(cueOffset(lyricClock('lyrics.draft.srt'), clockOf('render/a.wav', 'backing'), MANLIO), null);
});

test('bars on screen are Reaper bars', () => {
  assert.equal(rulerBar(20, MANLIO), 22);
  assert.equal(barToShow(1, 1, MANLIO), 8);
  assert.equal(barToShow(2, 3, MANLIO), 14);
  assert.equal(clock(65.9), '1:05');
});

test('srt: CRLF, a BOM, hours, accents, and markup kept as text', () => {
  const cues = parseSrt('\uFEFF1\r\n00:00:01,500 --> 00:00:02,000\r\nè già\r\npiù\r\n\r\n2\r\n01:00:00,000 --> 01:00:01,000\r\n<i>dai</i> 3 < 4\r\n');
  assert.deepEqual(cues[0], { start: 1.5, end: 2, text: 'è già\npiù' });
  assert.equal(cues[1].start, 3600);
  assert.equal(cues[1].text, 'dai 3 < 4');
  assert.equal(parseLyrics('lyrics.srt', SRT, MANLIO).length, 14, 'words that look like a tag are still words');
});

test('vtt without hours, and rubbish, do not throw', () => {
  assert.equal(parseSrt('WEBVTT\n\n00:01.000 --> 00:02.000\nciao')[0].start, 1);
  assert.deepEqual(parseSrt('not lyrics'), []);
});

test('bar lyrics are placed on the show clock and hold until the next one', () => {
  const cues = parseBars('# Titolo\n[bar 1] image: a.png\n\n[bar 2.3]\nUno\nDue\n[bar 4] blank\n', MANLIO);
  assert.equal(cues.length, 1);
  assert.deepEqual([cues[0].start, cues[0].end, cues[0].text], [14, 20, 'Uno\nDue']);
});

test('the line being sung, and nothing in a gap', () => {
  const cues = [{ start: 1, end: 2 }, { start: 3, end: 4 }];
  assert.deepEqual([0, 1, 1.9, 2.5, 3, 9].map((t) => cueAt(cues, t)), [-1, 0, 0, -1, 1, -1]);
});

test('midi: hits per drum per bar, and a note with velocity 0 is not a hit', () => {
  const o = outline(midi({ bars: 8 }).buffer);
  assert.equal(o.hits, 32);
  assert.equal(o.bars, 8);
  assert.deepEqual(o.rows.map((r) => [r.name, r.count, r.perBar[8]]), [['Kick', 16, 2], ['Snare', 16, 2]]);
  assert.deepEqual(outline(midi({ bars: 8, patches: true }).buffer).patches.map((p) => p.bar), [1, 5]);
  assert.throws(() => outline(new Uint8Array(20).buffer));
});

test('the set says how many pieces are left', () => {
  const set = createState().set();
  const s = setSummary(set);
  assert.equal(s.left, set.totals.total - set.totals.approved);
  assert.equal(Object.values(s.counts).reduce((a, b) => a + b), set.totals.total);
  assert.equal(s.songsDone, 1);
  assert.equal(setSummary({ order: [], totals: { approved: 0, total: 0 } }).left, 0);
});

test('every state has its own word and its own mark', () => {
  const all = Object.values(STATES);
  assert.equal(new Set(all.map((s) => s.word)).size, all.length);
  assert.equal(new Set(all.map((s) => s.mark)).size, all.length);
  assert.equal(shown({ state: 'needs_listen', check_again: true }), 'check_again');
  assert.equal(shown({ state: 'approved', check_again: false }), 'approved');
  assert.equal(rowLine({ approved: 1, total: 3, pieces: [{ state: 'needs_listen' }] }), '2 left, 1 ready to check');
  const odd = { approved: 0, total: 0, pieces: [], problem: 'The site cannot read this song.' };
  assert.equal(rowLine(odd), 'The site cannot read this song.');
  assert.equal(setSummary({ order: [odd] }).unreadable, 1);
});

test('todo filters are only the skills that have work', () => {
  const todo = [{ skill: 'drums' }, { skill: 'words' }, { skill: 'words' }, { skill: 'odd_job' }];
  assert.deepEqual(todoFilters(todo).map((f) => `${f.name} ${f.count}`), ['Drums 1', 'Words 2', 'Odd job 1']);
  assert.equal(filterTodo(todo, 'Words').length, 2);
  assert.equal(filterTodo(todo, '').length, 4);
});

test('people: an address never shows its domain', () => {
  assert.equal(person('anna@example.com'), 'anna');
  assert.equal(isMe('Anna', { name: 'Anna', email: 'a@example.com' }), true);
  assert.equal(isMe(null, { name: '', email: '' }), false);
  assert.equal(when('2026-12-22T10:00:00', Date.parse('2026-12-22T12:00:00Z')), '2 hours ago');
});

test('routes', () => {
  assert.deepEqual(parseRoute('#/song/a/b%20c?piece=lyrics'), { name: 'song', ref: 'a/b c', piece: 'lyrics' });
  assert.equal(parseRoute('').name, 'set');
  assert.equal(parseRoute('#/drive').name, 'drive');
  assert.equal(parseRoute('#/song/a').name, 'lost');
  assert.equal(parseRoute('#/song/%/b').name, 'lost');
  assert.equal(parseRoute(songHref('x/y&z', 'facts')).ref, 'x/y&z');
});

test('facts: only what changed is sent, with a comma accepted in the tempo', () => {
  const facts = { bpm: 116, key: '', bars: 0, count_in_bars: 2, time_signature: '4/4', notes: null };
  const form = toForm(facts);
  assert.equal(form.bars, '');
  assert.deepEqual(changes(form, facts), {});
  assert.deepEqual(changes({ ...form, bpm: '116,03', bars: '78' }, facts), { bpm: 116.03, bars: 78 });
  assert.deepEqual(changes({ ...toForm(MANLIO), bars: '' }, MANLIO), { bars: 0 });
  assert.deepEqual(Object.keys(check({ ...form, bpm: 'x', bars: '1.5', time_signature: '4', count_in_bars: '' })), ['bpm', 'time_signature', 'bars', 'count_in_bars']);
});

test('a card leads with one sound and one document; the rest waits', () => {
  const outs = ['audio', 'midi', 'midi', 'audio', 'text'].map((kind, i) => ({ kind, path: String(i) }));
  const { lead, rest } = leadOutputs(outs);
  assert.deepEqual(lead.map((o) => o.path), ['0', '1']);
  assert.equal(rest.length, 3);
  const media = songMedia(createState().page('tutti-in-fila/09-manlio'));
  assert.equal(media[0].path, 'stems/vocals.wav');
  assert.equal(new Set(media.map((m) => m.path)).size, media.length);
});

test('the inbox guesses from the file name, and does not guess what a sound is', () => {
  assert.deepEqual(['a.MID', 'b.srt', 'c.mp4', 'd.RPP', 'e.wav'].map(guessFolder), ['midi', 'lyrics', 'video', 'reaper', '']);
});
