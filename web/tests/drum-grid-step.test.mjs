import test from 'node:test';
import assert from 'node:assert/strict';
import { GRIDS, cellWidth } from '../editors/drums-grid.js';
import { cells } from '../editors/drums-model.js';

const section = { bar: 1, beat: 1, end_bar: 2, end_beat: 1, start: 0, duration: 4, bars: [{ bar: 1, start: 0, beats: 4, beat_seconds: 1 }] };

test('the grid can be made finer: quarters down to 32nds, triplets included', () => {
  assert.deepEqual(GRIDS.map(([n]) => n), [1, 2, 3, 4, 6, 8]);
  assert.deepEqual(cells(section, 4).slice(0, 3).map((c) => c.beat), [1, 1.25, 1.5]);
  assert.deepEqual(cells(section, 6).slice(0, 3).map((c) => c.beat), [1, 1.167, 1.333]);
});

test('a finer grid keeps a beat as wide as it was, unless the steps get too small to press', () => {
  assert.equal(cellWidth(96, 3), 32);
  assert.equal(cellWidth(96, 6), 16);
  assert.equal(cellWidth(72, 8), 14);
});
