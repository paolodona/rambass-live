import test from 'node:test';
import assert from 'node:assert/strict';
import { barsToWait, GLIDE, passed, scrolled, sung } from '../lib/prompter.js';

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
