import test from 'node:test';
import assert from 'node:assert/strict';
import * as P from '../editors/pedal-rules.js';

const facts = { bpm: 60, time_signature: '4/4', count_in_bars: 2, bars: 78 };
const sections = [{ name: 'intro', bar: 1, beat: 1 }, { name: 'verse', bar: 20, beat: 3 }, { name: 'solo', bar: 40, beat: 1 }];

test('sounds are named as on the pedal, and nothing it does not have gets through', () => {
  assert.equal(P.memoryName(' u3-2'), 'U03-2'); assert.equal(P.memoryName('P25-4'), 'P25-4');
  for (const bad of ['U51-1', 'U00-1', 'P26-1', 'U01-5', 'lead', '', null]) assert.equal(P.memoryName(bad), '');
});

test('what cannot be saved, in Reaper bars', () => {
  const rows = P.toRows([{ bar: 1, memory: 'U01-1' }, { bar: 1, memory: 'U01-2' }, { bar: 79, memory: 'U01-1' }, { bar: 5, memory: 'x' }]);
  const said = Object.values(P.problems(rows, facts)).join(' ');
  assert.match(said, /another change at bar 3/); assert.match(said, /stops at bar 80/); assert.match(said, /U01-1 to U50-4/);
  assert.deepEqual(P.problems(P.toRows([{ bar: 78, memory: 'P01-1' }]), facts), {});
});

test('changes sit under the part they come in, with what was on before', () => {
  const parts = P.bySection(P.toRows([{ bar: 20, memory: 'U01-2' }, { bar: 1, memory: 'U01-1', name: 'Clean' }]), sections);
  assert.deepEqual(parts.map((p) => [p.section.name, p.rows.map((r) => r.memory), p.coming?.memory ?? null]),
    [['intro', ['U01-1'], null], ['verse', ['U01-2'], 'U01-1'], ['solo', [], 'U01-2']]);
  assert.deepEqual(P.sheet([{ bar: 20, memory: 'U01-2', name: 'Lead' }], { sections, facts }), [{ bar: 22, memory: 'U01-2', name: 'Lead', part: 'verse' }]);
  assert.equal(P.sheet([{ bar: 4, memory: 'U01-2' }], { sections: [], facts })[0].part, '');
});

test('saved and typed are compared by meaning', () => {
  assert.equal(P.sameChanges([{ bar: 2, memory: 'u1-1', name: ' a' }], [{ bar: 2, memory: 'U01-1', name: 'a' }]), true);
  assert.equal(P.sameChanges([], [{ bar: 2, memory: 'U01-1', name: '' }]), false);
});
