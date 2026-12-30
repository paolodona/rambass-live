import test from 'node:test';
import assert from 'node:assert/strict';
import { DrumPlayer } from '../editors/drums-player.js';
import { loopSpan, DrumModel } from '../editors/drums-model.js';
import { Kit } from '../lib/kit.js';

// Two bars of 4 beats at 60 BPM.
const section = { bar: 1, beat: 1, start: 0, duration: 8, bars: [{ bar: 1, start: 0, beats: 4, beat_seconds: 1 }, { bar: 2, start: 4, beats: 4, beat_seconds: 1 }], clips: { ref: 'r' }, original: { duration: 8 } };

test('a selection goes to whole beats, whichever way it was dragged', () => {
  assert.deepEqual(loopSpan(section, 1.4, 3.2), { from: 1 / 8, to: 4 / 8 });
  assert.deepEqual(loopSpan(section, 3.2, 1.4), { from: 1 / 8, to: 4 / 8 });
  assert.deepEqual(loopSpan(section, 7.5, 99), { from: 7 / 8, to: 1 });
  assert.deepEqual(loopSpan(section, 2.5, 2.5), { from: 2 / 8, to: 3 / 8 });
});

class FakeContext {
  constructor() { this.currentTime = 0; this.sampleRate = 8000; this.started = []; this.destination = {}; FakeContext.last = this; }
  #node(more = {}) { const p = () => ({ value: 1, setTargetAtTime(v) { this.value = v; } }); return { gain: p(), threshold: p(), ratio: p(), attack: p(), release: p(), connect() {}, disconnect() {}, ...more }; }
  createGain() { return this.#node(); } createDynamicsCompressor() { return this.#node(); }
  createBuffer(_, n) { const data = new Float32Array(n); return { getChannelData: () => data }; }
  createBufferSource() { const s = this.#node({ playbackRate: { value: 1 }, start: (at, offset = 0) => { s.at = at; s.offset = offset; this.started.push(s); }, stop: (at) => { s.until = at; } }); return s; }
  async decodeAudioData() { return { clip: true }; }
  async resume() {} async close() {}
}
const wait = () => new Promise((r) => setTimeout(r, 90));
async function player(t, hits) {
  const asked = [];
  t.mock.method(globalThis, 'fetch', async (url) => { asked.push(String(url)); return new Response(String(url).includes('/clip?') ? new Uint8Array(4) : '', { status: String(url).includes('/clip?') ? 200 : 404 }); });
  const p = new DrumPlayer('a/b', { hits: () => hits, clicks: () => [], Context: FakeContext });
  t.after(() => p.close());
  return { p, asked };
}
const clips = () => FakeContext.last.started.filter((x) => x.buffer.clip);
const hitsAt = () => FakeContext.last.started.filter((x) => !x.buffer.clip).map((x) => Number(x.at.toFixed(2)));

test('a selection goes round on its own, with only its own hits', async (t) => {
  const { p } = await player(t, [{ at: 0, drum: 'kick', loud: 100 }, { at: 2, drum: 'snare', loud: 100 }, { at: 5, drum: 'kick', loud: 100 }]);
  p.setLoop({ from: 0.25, to: 0.5 });
  await p.play(section);
  const [first] = clips(); const ctx = FakeContext.last;
  assert.equal(first.offset, 2);
  assert.ok(Math.abs(first.until - first.at - 2) < 1e-9);
  assert.deepEqual(hitsAt(), [0.08]);
  ctx.currentTime = 2.0; await wait();
  assert.equal(clips()[1].offset, 2);
  assert.ok(Math.abs(clips()[1].at - first.until) < 1e-9);
  assert.deepEqual(hitsAt(), [0.08, 2.08]);
});

test('the line never shows before the selection, though the next time round is scheduled early', async (t) => {
  const { p } = await player(t, []);
  p.setLoop({ from: 0.25, to: 0.5 });
  await p.play(section);
  const ctx = FakeContext.last;
  assert.equal(p.where(), 0.25, 'nothing has sounded yet');
  ctx.currentTime = 1.95; await wait();   // 0.13 s of the first time round left
  assert.equal(clips().length, 2, 'the next one is scheduled already');
  assert.ok(Math.abs(p.where() - (2 + 1.87) / 8) < 1e-9, `still at the end of the first, not ${p.where()}`);
  ctx.currentTime = 2.08; assert.equal(p.where(), 0.25);
  ctx.currentTime = 2.58; assert.ok(Math.abs(p.where() - 2.5 / 8) < 1e-9);
});

test('at half speed the recording is asked for slow and the hits are twice as far apart', async (t) => {
  const { p, asked } = await player(t, [{ at: 0, drum: 'kick', loud: 100 }, { at: 0.04, drum: 'snare', loud: 100 }]);
  p.setSpeed(50);
  await p.play(section);
  assert.ok(asked.some((u) => u.includes('speed=50')), asked.join());
  assert.ok(Math.abs(clips()[0].until - clips()[0].at - 16) < 1e-9);
  assert.deepEqual(hitsAt(), [0.08, 0.16]);
});

test('a hit is not sounded on its own while the part is playing', async (t) => {
  const { p } = await player(t, []);
  await p.play(section);
  const before = FakeContext.last.started.length;
  p.tap('kick', 100);
  assert.equal(FakeContext.last.started.length, before);
  p.stop(); p.tap('kick', 100);
  assert.equal(FakeContext.last.started.length, before + 1);
});

test('a hit dragged to another row changes drum, and can change time in the same drag', () => {
  const m = new DrumModel({ bars: 2, count_in_bars: 2, instruments: ['tom_mid', 'tom_low'], sections: [{ ...section, name: 'a', end_bar: 3, end_beat: 1, hits: [[1, 2, 'tom_mid', 90]] }], notes: [] });
  const s = m.sections[0];
  m.move(s, { bar: 1, beat: 2, drum: 'tom_mid' }, { bar: 1, beat: 2, drum: 'tom_low' });
  assert.deepEqual(m.hits(s).map((x) => [x.beat, x.drum]), [[2, 'tom_low']]);
  assert.ok(m.edits().some((e) => e.kind === 'swap-hit' && e.instrument === 'tom_mid' && e.swap_to === 'tom_low'));
  m.undo(); assert.equal(m.dirty, false);
  m.move(s, { bar: 1, beat: 2, drum: 'tom_mid' }, { bar: 1, beat: 3, drum: 'tom_low' });
  assert.deepEqual(m.hits(s).map((x) => [x.beat, x.drum]), [[3, 'tom_low']]);
  m.undo(); assert.equal(m.dirty, false);
});

test('play starts at the loop, also when asked for the start of the section', async (t) => {
  const { p } = await player(t, []);
  p.setLoop({ from: 0.25, to: 0.5 });
  await p.play(section, 0);
  assert.equal(clips()[0].offset, 2);
  p.stop(); await p.play(section, 0.375);
  assert.equal(clips().at(-1).offset, 3);
});

test('toms that share a recording are still told apart by pitch, the higher the higher', async () => {
  const ctx = new FakeContext(); const kit = new Kit(ctx, {});
  const buffer = { clip: true };
  for (const name of ['tom_highest', 'tom_high', 'tom_high_mid', 'snare']) kit.samples.set(name, [{ upto: 127, buffer }]);
  const rate = (name) => { const s = kit.play(name, 0, 100).source; return s.playbackRate?.value ?? 1; };
  const [highest, high, mid, snare] = ['tom_highest', 'tom_high', 'tom_high_mid', 'snare'].map(rate);
  assert.ok(highest > high && high > mid, `${highest} ${high} ${mid}`);
  assert.equal(mid, 1); assert.equal(snare, 1);
});
