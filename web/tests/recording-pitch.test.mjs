import test from 'node:test';
import assert from 'node:assert/strict';
import { previewUrl } from '../api.js';
import { toForm, changes } from '../lib/facts.js';

test('a shifted copy has its own address', () => {
  assert.ok(!previewUrl('a/b', 'source/x.wav', 'abc').includes('shift'));
  assert.ok(previewUrl('a/b', 'source/x.wav', 'abc', -1).endsWith('&shift=-1'));
});

test('the recording tuning can be unknown, which is not standard', () => {
  assert.equal(toForm({}).recording_tuning, '');
  assert.equal(toForm({ recording_tuning: 0 }).recording_tuning, '0');
  const form = toForm({ recording_tuning: null });
  assert.deepEqual(changes({ ...form, recording_tuning: '-1' }, {}), { recording_tuning: -1 });
  assert.deepEqual(changes({ ...form, recording_tuning: '' }, { recording_tuning: -1 }), { recording_tuning: 'unknown' });
});
