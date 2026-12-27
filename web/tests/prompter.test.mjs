import test from 'node:test';
import assert from 'node:assert/strict';
import { barsToWait, countIn, GLIDE, passed, scrolled, sung } from '../lib/prompter.js';

const LINES = [{ start: 8, end: 10 }, { start: 10.1, end: 12 }, { start: 30, end: 32 }];

test('a line goes up as soon as it has passed, smoothly, and the next is there when it is sung', () => {
  assert.equal(scrolled(LINES, 9), 0);
  assert.ok(scrolled(LINES, passed(LINES, 0) + GLIDE / 2) > 0.4);
  assert.equal(scrolled(LINES, 11), 1);
  assert.equal(scrolled(LINES, 13), 2, 'the line after a long pause waits at the top');
  assert.equal(scrolled(LINES, 99), 2, 'the last line stays');
});

test('the text never jumps and never goes back', () => {
  const quick = Array.from({ length: 12 }, (_, i) => ({ start: i * 0.4, end: i * 0.4 + 0.39 }));
  for (const lines of [LINES, quick]) {
    for (let t = 0; t < 40; t += 1 / 60) {
      const step = scrolled(lines, t + 1 / 60) - scrolled(lines, t);
      assert.ok(step >= 0 && step < 0.12, `${t}: ${step}`);
    }
  }
});

test('a long part without singing is counted down in bars, a breath is not', () => {
  assert.equal(barsToWait(LINES, 0, 4), 2);
  assert.equal(barsToWait(LINES, 22.1, 4), 2);
  assert.equal(barsToWait(LINES, 29, 4), 1);
  assert.equal(barsToWait(LINES, 9, 4), 0);
  assert.equal(barsToWait(LINES, 10.05, 4), 0);
  assert.equal(barsToWait(LINES, 40, 4), 0);
  assert.equal(sung(LINES, 31), 2);
});

test('the count-in is seen on the very beats that are heard, and is gone on the first of the song', () => {
  const clicks = [[0, 1, 1], [1, 1, 2], [2, 1, 3], [3, 1, 4], [4, 2, 1], [5, 2, 2], [6, 2, 3], [7, 2, 4]];
  assert.equal(countIn(clicks, 8, -0.01), null);
  assert.deepEqual(countIn(clicks, 8, 0), { bar: 1, bars: 2, beat: 1, beats: 4, last: false, fresh: 1 });
  const late = countIn(clicks, 8, 7.75);
  assert.deepEqual([late.bar, late.beat, late.last, late.fresh], [2, 4, true, 0.25]);
  assert.equal(countIn(clicks, 8, 8), null);
  assert.equal(countIn([], 0, 0), null, 'a song without a count-in');
});
