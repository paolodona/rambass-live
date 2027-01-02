// The looks behind the lyrics: every song has one of its own, and a frame is a function of time.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, existsSync } from 'node:fs';
import { drawWall, lineAt, rowsFor, staggered } from '../lib/looks/wall.js';
import { LOOKS, keyOf, lookFor } from '../lib/looks/songs.js';
import { SCENES } from '../lib/looks/scenes.js';
import { ENTRANCES } from '../lib/looks/entrances.js';
import { FONTS } from '../lib/looks/fonts.js';

const root = new URL('../../', import.meta.url);
const refs = readdirSync(new URL('songs/', root), { withFileTypes: true })
  .filter((a) => a.isDirectory() && a.name !== '_template')
  .flatMap((a) => readdirSync(new URL(`songs/${a.name}/`, root), { withFileTypes: true })
    .filter((s) => s.isDirectory()).map((s) => `${a.name}/${s.name}`));

/** A canvas that writes down what it was asked to do. */
function pen() {
  const log = [];
  const ctx = new Proxy({ log }, {
    get(target, name) {
      if (name in target) return target[name];
      if (name === 'measureText') return (s) => ({ width: s.length * parseFloat(ctx.font || '10') * 0.5 });
      if (name === 'createLinearGradient' || name === 'createRadialGradient') return () => ({ addColorStop() {} });
      return (...args) => { log.push(`${String(name)} ${args.map((a) => (typeof a === 'number' ? a.toFixed(2) : a)).join(',')}`); };
    },
    set(target, name, value) { target[name] = value; if (name === 'fillStyle') log.push(`fill ${value}`); return true; },
  });
  return ctx;
}

const song = (ref, lines = []) => ({ ref, title: 'Titolo', bpm: 120, countIn: 4, lines });

// Songs are not in git: only a checkout that ran `rambass pull` has them to compare with.
test('every song folder has a look of its own, and no look is left over', { skip: !refs.length && 'no songs here: `rambass pull` brings them' }, () => {
  assert.deepEqual(Object.keys(LOOKS).sort(), refs.map(keyOf).sort());
});

test('a look is found whatever number the song has on its album', () => {
  assert.equal(keyOf('tutti-in-fila/09-manlio'), 'tutti-in-fila/manlio');
  assert.equal(lookFor('tutti-in-fila/99-manlio'), LOOKS['tutti-in-fila/manlio']);
  assert.ok(lookFor('new-album/01-not-designed-yet'), 'a new song still gets a look');
});

test('no two songs look the same, and every part of a look exists', () => {
  const seen = new Set();
  for (const [key, look] of Object.entries(LOOKS)) {
    const id = [look.scene, look.entrance, look.font, ...look.palette].join();
    assert.ok(!seen.has(id), `${key} repeats another song`);
    seen.add(id);
    assert.ok(SCENES[look.scene], `${key}: scene ${look.scene}`);
    assert.ok(ENTRANCES[look.entrance], `${key}: entrance ${look.entrance}`);
    assert.ok(look.font in FONTS, `${key}: font ${look.font}`);
    assert.ok(look.about, `${key}: says what it is`);
  }
});

test('the fonts named are files in the repository', () => {
  for (const file of Object.values(FONTS)) assert.ok(existsSync(new URL(`web/fonts/${file}`, root)), file);
});

test('a line is up from its start until its end, and a later one wins', () => {
  const lines = [{ start: 5, end: 7, text: 'a' }, { start: 6.5, end: 9, text: 'b' }];
  assert.equal(lineAt(lines, 4.9), null);
  assert.equal(lineAt(lines, 5).text, 'a');
  assert.equal(lineAt(lines, 6.6).text, 'b');
  assert.equal(lineAt(lines, 9), null);
});

test('a line too wide for the screen is broken into rows, and then made smaller', () => {
  const measure = (s, size) => s.length * size * 0.5;
  assert.deepEqual(rowsFor('uno due', 100, measure, 1000, 500).rows, ['uno due']);
  const long = rowsFor('parola '.repeat(20).trim(), 100, measure, 1000, 400);
  assert.ok(long.rows.length > 1 && long.size < 100);
  assert.ok(long.rows.every((r) => measure(r, long.size) <= 1000));
});

test('every look draws, and the same moment draws the same picture', () => {
  const lines = [{ start: 5, end: 8, text: 'Brum brum CAKE luna' }, { start: 8, end: 11, text: 'Non pensar\nai tuoi giorni' }];
  for (const ref of refs) {
    for (const t of [0, 2, 5.05, 6.3, 9, 500]) {
      const a = pen(); const b = pen();
      drawWall(a, song(ref, lines), t);
      drawWall(b, song(ref, lines), t);
      assert.ok(a.log.length > 3, `${ref} at ${t}`);
      assert.deepEqual(a.log, b.log, `${ref} at ${t}`);
      assert.ok(!a.log.some((l) => /NaN|Infinity|undefined/.test(l)), `${ref} at ${t}: ${a.log.find((l) => /NaN|Infinity|undefined/.test(l))}`);
    }
  }
});

test('the title is up during the count-in, the words after it', () => {
  const said = (t) => { const c = pen(); drawWall(c, song('tutti-in-fila/09-manlio', [{ start: 5, end: 8, text: 'parole' }]), t); return c.log.filter((l) => l.startsWith('fillText')).join('|'); };
  assert.match(said(1), /Titolo/);
  assert.doesNotMatch(said(6), /Titolo/);
  assert.match(said(6), /parole/);
});

// Measured on the first looks: every arrival ran 15% past its place (190 px for a word sliding
// in) and came back, so the words could not be read until they stopped.
test('an arriving word barely goes past its place', () => {
  const far = { dx: 1280 * 0.03, dy: 500 * 0.03, rot: (Math.PI * 2 / 3) * 0.03, scale: 0.03 };
  for (const name of ['slide', 'pop', 'drop', 'rise', 'twist', 'spin']) {
    const from = ENTRANCES[name]({ age: 0, k: 0, i: 1, t: 0, beat: 0 });
    for (let age = 0; age <= 1.5; age += 0.005) {
      const m = ENTRANCES[name]({ age, k: 0, i: 1, t: age, beat: 0 });
      for (const key of ['dx', 'dy', 'rot']) {
        if (!from[key]) continue;
        const past = -(m[key] || 0) * Math.sign(from[key]); // beyond its place, away from where it came
        assert.ok(past <= far[key], `${name} ${key} at ${age.toFixed(3)}: ${past}`);
      }
      assert.ok((m.scale ?? 1) <= 1 + far.scale, `${name} scale at ${age.toFixed(3)}: ${m.scale}`);
    }
  }
});

test('a long line has all arrived within a second, however many words it has', () => {
  const text = 'parola '.repeat(18).trim();
  for (const ref of refs) {
    const look = lookFor(ref);
    if (look.entrance === 'type') continue;
    const still = (k) => ENTRANCES[look.entrance]({ age: 1.2, k: staggered(k, 18), i: 0, t: 6, beat: 12 });
    const m = still(17);
    assert.ok((m.scale ?? 1) > 0.9 && (m.alpha ?? 1) > 0.9, `${ref}: ${text.length}`);
  }
});
