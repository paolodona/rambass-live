import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import { byEar } from '../editors/arrangement.js';
import { drafts } from '../lib/drafts.js';
import { setPitch } from '../lib/pitch.js';

// Just enough Web Audio and network for a recording to open: a minute of silence.
const node = () => ({ gain: { value: 0 }, connect: (to) => to, start() {}, stop() {}, disconnect() {} });
globalThis.AudioContext = class {
  currentTime = 0; sampleRate = 8000; destination = {};
  resume() { return Promise.resolve(); }
  createGain() { return node(); }
  createBufferSource() { return node(); }
  createBuffer(_, length) { const data = new Float32Array(length); return { getChannelData: () => data }; }
};
globalThis.OfflineAudioContext = class {
  async decodeAudioData() { const data = new Float32Array(8000); return { numberOfChannels: 1, duration: 60, sampleRate: 8000, length: 8000, getChannelData: () => data }; }
};
const asked = [];
globalThis.fetch = async (url) => { asked.push(String(url)); return { status: 206, ok: true, body: null, headers: { get: () => null }, arrayBuffer: async () => new ArrayBuffer(8) }; };

test('flicking the pitch while tapping the tempo keeps the taps', async () => {
  installDom();
  const s = createState().page('tutti-in-fila/09-manlio');
  const source = { path: 'source/song.wav', kind: 'audio', label: 'Original recording', shift: -1 };
  const song = { ...s, pitch: { shift: -1 }, pieces: s.pieces.map((p) => ({ ...p, outputs: p.key === 'facts' ? [source] : [] })) };
  const view = byEar(song, { drafts, api: async () => ({ recording: null, tempo_changes: [] }), refresh() {} });
  view.mode(['tempo', 'bar1', 'last']);
  const settle = () => new Promise((r) => setTimeout(r, 10));
  try {
    await view.start();
    const button = (focus) => view.el.querySelectorAll('button').find((b) => b.attrs['data-focus'] === focus);
    button('tab-tempo').listeners.click[0]({ currentTarget: button('tab-tempo') });
    const tap = () => view.el.querySelectorAll('button').find((b) => b.attrs['data-focus'] === 'ear-tap');
    for (const at of [1000, 1500, 2000]) tap().listeners.pointerdown[0]({ button: 0, timeStamp: at });
    assert.match(view.el.textContent, /3 taps\. Keep going\./);
    const before = asked.length;
    setPitch(song.ref, 'original');
    await settle();
    assert.ok(asked.slice(before).some((u) => !u.includes('shift=')), 'the other copy was fetched');
    assert.match(view.el.textContent, /3 taps\. Keep going\./);
    tap().listeners.pointerdown[0]({ button: 0, timeStamp: 2500 });
    assert.match(view.el.textContent, /4 taps\. Keep going\./);
  } finally { view.stop(); setPitch(song.ref, 'gig'); }
});
