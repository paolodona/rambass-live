import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import { byEar } from '../editors/arrangement.js';
import { newRow, sectionLengths } from '../editors/arrangement-rules.js';
import { drafts } from '../lib/drafts.js';

// Only as much of Web Audio as the click needs.
const node = () => ({ gain: { value: 0 }, connect: (to) => to, start() {}, stop() {}, disconnect() {} });
globalThis.AudioContext = class {
  currentTime = 0; sampleRate = 8000; destination = {};
  resume() { return Promise.resolve(); }
  createGain() { return node(); }
  createBufferSource() { return node(); }
  createBuffer(_, length) { const data = new Float32Array(length); return { getChannelData: () => data }; }
};

test('the button that plays a section also stops it', async () => {
  installDom();
  const s = createState().page('tutti-in-fila/09-manlio');
  const view = byEar({ ...s, pieces: s.pieces.map((p) => ({ ...p, outputs: [] })) }, { drafts, api: async () => ({ recording: null, tempo_changes: [] }), refresh() {} });
  view.mode(['sections', 'bar1']);
  await view.start();
  const all = (start) => view.el.querySelectorAll('button').filter((b) => String(b.attrs['data-focus']).startsWith(start));
  const hear = all('hear-');
  const press = async (b) => { b.listeners.click[0]({ currentTarget: b }); await new Promise((r) => setTimeout(r, 5)); };
  const sounding = () => hear.map((b) => b.attrs['aria-pressed'] === 'true');
  const playing = () => all('ear-play')[0].textContent === 'Pause';
  try {
    await press(hear[1]);
    assert.ok(playing());
    assert.deepEqual(sounding(), [false, true, false]);
    assert.match(hear[1].attrs['aria-label'], /^Stop /);
    await press(hear[2]);                       // another section: play that one instead
    assert.deepEqual(sounding(), [false, false, true]);
    await press(hear[2]);
    assert.ok(!playing(), 'the second press stops the sound');
    assert.deepEqual(sounding(), [false, false, false]);
    assert.match(hear[2].attrs['aria-label'], /^Listen from /);
  } finally { view.stop(); }
});


test('each section says how long it is, up to the next one or the last bar', () => {
  const rows = [newRow('a', { bar: 1, beat: 1 }), newRow('b', { bar: 9, beat: 1 }), newRow('c', { bar: 17, beat: 3 }), newRow('d', { bar: 18, beat: 1 })];
  const long = (facts) => Object.values(sectionLengths([rows[2], rows[0], rows[3], rows[1]], facts));
  const byName = sectionLengths(rows, { time_signature: '4/4', bars: 18 });
  assert.deepEqual(rows.map((r) => byName[r.id]), ['8 bars', '8 bars 2 beats', '2 beats', '1 bar']);
  assert.equal(long({ time_signature: '4/4' }).length, 3, 'nobody has said where the band stops');
});
