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

const sent = () => { const all = []; return { all, save: async (levels, replace) => { all.push([levels, replace]); return { ...levels }; } }; };
const slide = (slider, value) => { slider.value = value; slider.listeners.input[0](); return slider.listeners.change[0](); };

test('a volume for each drum of the section, sent to the site for everybody, one drum at a time', async () => {
  const el = installDom();
  const levels = {}; const heard = []; const site = sent();
  const panel = drumLevels('a/volumes', levels, (drum) => heard.push(drum), site.save);
  panel.use({ crash: 0.8 });
  panel.draw(['crash', 'kick']);
  el.append(panel.el);
  const [crash, kick] = el.querySelectorAll('input');
  assert.equal(crash.value, '80'); assert.equal(kick.value, '100');
  await slide(crash, '60');
  assert.equal(levels.crash, 0.6); assert.deepEqual(heard, ['crash']);
  assert.match(panel.el.textContent, /60%/);
  await slide(kick, '100');
  // Full is said too, or a drum brought back up would stay down for the others.
  assert.deepEqual(site.all, [[{ crash: 0.6 }, false], [{ kick: 1 }, false]]);
  await el.querySelectorAll('button')[0].listeners.click[0]({});
  assert.deepEqual(levels, {}); assert.deepEqual(site.all[2], [{}, true]);
});

test('volumes set in this browser before the site kept them go up with the next change', async () => {
  const el = installDom(); const site = sent(); const levels = {};
  drafts.set('a/old.drums.levels', { snare: 1.25, kick: 1.35 });
  const panel = drumLevels('a/old', levels, () => {}, site.save);
  panel.use(null);                                   // the site has none for this song yet
  assert.deepEqual(levels, { snare: 1.25, kick: 1.35 });
  panel.draw(['kick', 'snare']); el.append(panel.el);
  await slide(el.querySelectorAll('input')[0], '120');
  assert.deepEqual(site.all, [[{ snare: 1.25, kick: 1.2 }, false]]);
  assert.equal(drafts.get('a/old.drums.levels'), undefined);
});

test('the site wins over what this browser remembers', () => {
  installDom(); const levels = {};
  drafts.set('a/both.drums.levels', { snare: 0.5 });
  drumLevels('a/both', levels, () => {}, sent().save).use({ kick: 0.9 });
  assert.deepEqual(levels, { kick: 0.9 });
});

test('a volume for all the drums together, to mix them against the band, kept with the others', async () => {
  const el = installDom(); const site = sent(); const levels = {}; let changed = 0;
  const panel = drumLevels('a/master', levels, () => {}, site.save, () => {}, () => { changed += 1; });
  panel.use({ master: 0.7, kick: 1.2 });
  el.append(panel.master);
  const [all] = el.querySelectorAll('input');
  assert.equal(all.value, '70');
  const before = changed;
  all.value = '55'; all.listeners.input[0]();
  assert.equal(levels.master, 0.55); assert.ok(changed > before, 'heard while it is dragged');
  await all.listeners.change[0]();
  assert.deepEqual(site.all, [[{ master: 0.55 }, false]]);
  panel.draw(['kick']); el.append(panel.el);
  await el.querySelectorAll('button')[0].listeners.click[0]({});
  assert.equal(all.value, '100'); assert.equal(levels.master, undefined);
});
