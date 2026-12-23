import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { drumLevels } from '../editors/drums-levels.js';
import { Kit, gainOf } from '../lib/kit.js';
import { drafts } from '../lib/drafts.js';

function context() {
  const node = () => ({ gain: { value: 1, setTargetAtTime() {} }, connect() {}, disconnect() {}, start() {}, stop() {} });
  return { currentTime: 0, sampleRate: 8000, createGain: node, createBufferSource: node, createBuffer: (_, n) => ({ getChannelData: () => new Float32Array(n) }) };
}

test('a drum turned down is quieter, and how hard it was hit stays the same', () => {
  const kit = new Kit(context(), {});
  kit.levels.crash = 0.5;
  assert.equal(kit.play('crash', 0, 100).gain.gain.value, gainOf(100) * 0.5);
  assert.equal(kit.play('kick', 0, 100).gain.gain.value, gainOf(100));
});

test('a volume for each drum of the section, kept for the song', () => {
  const el = installDom();
  const levels = {}; const heard = [];
  const panel = drumLevels('a/volumes', levels, (drum) => heard.push(drum));
  panel.draw(['crash', 'kick']);
  el.append(panel.el);
  const [crash, kick] = el.querySelectorAll('input');
  assert.equal(kick.value, '100');
  crash.value = '60'; crash.listeners.input[0](); crash.listeners.change[0]();
  assert.equal(levels.crash, 0.6); assert.deepEqual(heard, ['crash']);
  assert.match(panel.el.textContent, /60%/);
  assert.deepEqual(drafts.get('a/volumes.drums.levels'), { crash: 0.6 });
  const again = {}; drumLevels('a/volumes', again, () => {});
  assert.deepEqual(again, { crash: 0.6 });
  const other = {}; drumLevels('a/another', other, () => {});
  assert.deepEqual(other, {});
  el.querySelectorAll('button')[0].listeners.click[0]({});
  assert.deepEqual(levels, {}); assert.equal(drafts.get('a/volumes.drums.levels'), undefined);
});
