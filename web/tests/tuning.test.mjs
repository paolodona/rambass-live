import test from 'node:test';
import assert from 'node:assert/strict';
import { toForm, changes, check, sounds, keyLine, TUNINGS } from '../lib/facts.js';

test('the tunings the band uses, in semitones', () => {
  assert.deepEqual(TUNINGS.map(([v]) => v), ['0', '-1', '-2', '-3', '-4']);
});

test('a song without a tuning is in standard, and only a change is sent, as a number', () => {
  const form = toForm({ bpm: 120, time_signature: '4/4', count_in_bars: 2 });
  assert.equal(form.tuning, '0');
  assert.deepEqual(changes(form, {}).tuning, undefined);
  assert.deepEqual(changes({ ...toForm({ tuning: -2 }), tuning: '0' }, { tuning: -2 }), { tuning: 0 });
  assert.equal(check(form).tuning, undefined);
});

test('the sounding key is worked out from the shapes and the tuning', () => {
  assert.equal(sounds('Em', -2), 'Dm');
  assert.equal(sounds('E', -1), 'Eb');
  assert.equal(sounds('C minor', -2), 'Bb minor');
  assert.equal(sounds('F#m', -1), 'Fm');
  assert.equal(sounds('Em', 0), '');
  assert.equal(sounds('', -2), '');
  assert.equal(sounds('boh', -2), '');   // free text that is not a key says nothing
});

test('the line under the title', () => {
  assert.equal(keyLine({ key: 'Em', tuning: 0 }), 'key Em');
  assert.equal(keyLine({ key: 'Em', tuning: -2 }), 'key Em, tuned 1 step down (sounds Dm)');
  assert.equal(keyLine({ key: '', tuning: -1 }), 'tuned half a step down');
  assert.equal(keyLine({ key: '', tuning: 0 }), '');
});
