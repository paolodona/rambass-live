import test from 'node:test';
import assert from 'node:assert/strict';
import { barOf, WAVE_HIGH } from '../editors/drums-grid.js';

test('the loudest hit fills the row and a quiet hi-hat is still there to see', () => {
  assert.ok(WAVE_HIGH >= 100);
  assert.equal(barOf(0.8, 0.8), 1);
  assert.equal(barOf(0, 0.8), 0);
  // A tenth of the loudest hit, about 20 dB under it, gets a quarter of the row and not a tenth.
  assert.ok(barOf(0.08, 0.8) > 0.24 && barOf(0.08, 0.8) < 0.3);
  assert.ok(barOf(0.4, 0.8) > barOf(0.2, 0.8));
});
