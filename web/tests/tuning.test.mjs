import test from 'node:test';
import assert from 'node:assert/strict';
import { toForm, changes, check, sounds, keyLine, heard, TUNINGS } from '../lib/facts.js';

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

test('the key the album recording sounds in: said, cleared, checked, and on the line', () => {
  assert.equal(toForm({}).recording_key, '');
  assert.deepEqual(changes({ ...toForm({ key: 'Dm' }), recording_key: ' C#m ' }, { key: 'Dm' }), { recording_key: 'C#m' });
  assert.deepEqual(changes({ ...toForm({ recording_key: 'C#m' }), recording_key: '' }, { recording_key: 'C#m' }), { recording_key: '' });
  const form = toForm({ bpm: 116, time_signature: '4/4', count_in_bars: 2 });
  assert.equal(check({ ...form, recording_key: 'Ebm' }).recording_key, undefined);
  assert.equal(check({ ...form, recording_key: 'D#' }).recording_key, undefined);
  assert.equal(check({ ...form, recording_key: 'sort of C#' }).recording_key, 'Write it like Dm or F#, or leave it empty.');
  assert.equal(keyLine({ key: 'Dm', tuning: -2, recording_key: 'Dm', recording_tuning: -1 }), 'key Dm, tuned 1 step down (sounds Cm), the album sounds C#m');
  assert.equal(keyLine({ key: 'Dm', tuning: -2, recording_tuning: -1 }), 'key Dm, tuned 1 step down (sounds Cm)');
  assert.equal(keyLine({ key: 'Dm', tuning: 0, recording_key: '' }), 'key Dm');
});

test('how the drums are placed is a fact: the transcription\'s own reading, or the beats of the recording', async () => {
  const { FIELDS, PLACEMENTS } = await import('../lib/facts.js');
  assert.ok(FIELDS.includes('drum_placement'));
  assert.deepEqual(PLACEMENTS.map(([v]) => v), ['', 'own']);
  const facts = { bpm: 120, time_signature: '4/4', count_in_bars: 2 };
  const form = toForm(facts);
  assert.equal(form.drum_placement, '');
  assert.equal(changes(form, facts).drum_placement, undefined);
  assert.deepEqual(changes({ ...form, drum_placement: 'map' }, facts), { drum_placement: 'map' });
  assert.deepEqual(changes({ ...toForm({ drum_placement: 'map' }), drum_placement: '' }, { drum_placement: 'map' }), { drum_placement: '' });
});

test('the form says in words how the record sounds against the gig', () => {
  const say = (f) => heard(toForm(f));
  const tutti = { key: 'Dm', tuning: -2, recording_tuning: -1 };
  assert.equal(say(tutti), 'At the gig it sounds Cm. On the record it sounds C#m: half a step higher than the gig.');
  assert.equal(say({ ...tutti, recording_key: 'Dm' }), say(tutti));
  assert.match(say({ ...tutti, recording_key: 'Em' }), /Ebm: 1½ steps higher than the gig/);
  assert.match(say({ key: 'Em', tuning: 0, recording_tuning: -1 }), /half a step lower than the gig/);
  assert.match(say({ key: 'Em', tuning: -2, recording_tuning: -2 }), /the same pitch as the gig/);
  assert.equal(say({ tuning: -2, recording_tuning: -1 }), 'On the record it is half a step higher than the gig.');
  assert.equal(say({ key: 'Dm', tuning: -2 }), 'At the gig it sounds Cm.');
  assert.equal(say({}), '');
});
