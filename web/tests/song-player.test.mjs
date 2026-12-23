import test from 'node:test';
import assert from 'node:assert/strict';
import { songClock, sectionBlocks, sayPlace } from '../lib/songplayer.js';

const facts = { bpm: 60, time_signature: '4/4', count_in_bars: 2, bars: 8 };
const sections = [{ name: 'verse', bar: 3, beat: 3 }, { name: 'intro', bar: 1, beat: 1 }];
const song = { facts, sections };
const backing = { path: 'render/base.wav', clock: 'base' };

test('the bar said is the Reaper one, with the section that is sounding', () => {
  const g = songClock(song, backing, {});
  assert.equal(sayPlace(g, 0, song), 'Bar 3 beat 1 · intro');
  assert.equal(sayPlace(g, 10.2, song), 'Bar 5 beat 3 · verse');      // musical 3.3, two count-in bars
});

test('a file on the show clock starts with the count-in', () => {
  const g = songClock(song, { path: 'video/a.mp4', clock: 'show' }, {});
  assert.equal(sayPlace(g, 0, song), 'Before the song');
  assert.equal(sayPlace(g, 8, song), 'Bar 3 beat 1 · intro');
});

test('the recording follows what was measured, else the bar 1 somebody marked', () => {
  const source = { path: 'source/a.wav', clock: 'recording' };
  const measured = { source: 'a.wav', anchors: [{ bar: 1, beat: 1, at: 5 }, { bar: 2, beat: 1, at: 9.4 }] };
  assert.equal(songClock(song, source, { recording: measured }).timeAt(4), 9.4);
  assert.equal(songClock(song, source, { barOne: { 'source/a.wav': 2.5 } }).timeAt(0), 2.5);
});

test('no bars where one steady tempo does not hold', () => {
  assert.equal(songClock(song, backing, { tempo_changes: [{ bar: 5, bpm: 90 }] }), null);
  assert.equal(sayPlace(null, 3, song), '');
});

test('each section is a block up to the next one, the last up to where the band stops', () => {
  const blocks = sectionBlocks(songClock(song, backing, {}), song, 100);
  assert.deepEqual(blocks.map((b) => [b.label, b.start, b.end]), [['intro', 0, 10], ['verse', 10, 32]]);
  assert.ok(blocks.every((b) => b.move === 'none'));
});
