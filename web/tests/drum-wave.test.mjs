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

// Paolo, 2026-12-29, Tutti In Fila intro-stops: scrolled to the end, every attack of the original
// sat one 16th left of its hit while it sounded right. A hit on the last step hangs past the grid,
// the grid then scrolls further than the rows are wide, and the sticky picture of the sound is
// pushed left by that much. The rows have to be wide enough for the overhang.
test('the grid has room after its last step, so the picture of the sound is not pushed along', async () => {
  const { readFile } = await import('node:fs/promises');
  const css = await readFile(new URL('../styles.css', import.meta.url), 'utf8');
  assert.match(css, /\.dg-inner \{[^}]*width: calc\(var\(--name\) \+ var\(--w\) \+ var\(--cell\)\)/);
});
