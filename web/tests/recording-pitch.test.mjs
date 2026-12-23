import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { audioPlayer, pitchLine } from '../lib/player.js';
import { previewUrl } from '../api.js';
import { toForm, changes } from '../lib/facts.js';

test('a shifted copy has its own address', () => {
  assert.ok(!previewUrl('a/b', 'source/x.wav', 'abc').includes('shift'));
  assert.ok(previewUrl('a/b', 'source/x.wav', 'abc', -1).endsWith('&shift=-1'));
});

test('a player says what has been done to the pitch, and can undo it', () => {
  installDom();
  assert.equal(pitchLine({ shift: -1 }), 'Shifted half a step down to match the gig.');
  assert.equal(pitchLine({ shift: 2 }), 'Shifted 1 step up to match the gig.');
  assert.match(pitchLine({ pitch_unknown: true }), /Original pitch/);
  assert.equal(pitchLine({}), '');
  const { el } = audioPlayer('a/b', { path: 'source/x.wav', label: 'Original recording', shift: -1 });
  const swap = el.querySelectorAll('button').find((b) => b.textContent === 'Hear the original pitch');
  swap.listeners.click[0]();
  assert.match(el.textContent, /Original pitch, not the one of the gig\./);
  assert.equal(swap.textContent, 'Hear it at the gig pitch');
});

test('the recording tuning can be unknown, which is not standard', () => {
  assert.equal(toForm({}).recording_tuning, '');
  assert.equal(toForm({ recording_tuning: 0 }).recording_tuning, '0');
  const form = toForm({ recording_tuning: null });
  assert.deepEqual(changes({ ...form, recording_tuning: '-1' }, {}), { recording_tuning: -1 });
  assert.deepEqual(changes({ ...form, recording_tuning: '' }, { recording_tuning: -1 }), { recording_tuning: 'unknown' });
});
