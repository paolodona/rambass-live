import test from 'node:test';
import assert from 'node:assert/strict';
import { ready } from '../lib/ready.js';

const good = () => ({
  show: { problems: [], songs: [{ title: 'Uno', pedal: [{ at: 0 }], problems: [] }] }, damaged: [],
  engine: { card: 'USB Audio', usual: 'Realtek', outs: ['GX-100'], ins: ['GX-100'], measuring: null },
  screens: { now: { wall: {}, prompter: {} } }, settings: { sound: { label: 'USB Audio' }, pedalOut: 'GX-100', pedalIn: 'GX-100', foot: { key: 'cc 80 ch 1' } },
  checks: [{ id: 'sleep', title: 'It never goes to sleep', ok: true }], computer: { battery: false, low: false },
});

test('nothing to say when all is well', () => assert.deepEqual(ready(good()), []));
test('no show is the only thing worth saying', () => assert.equal(ready({ ...good(), show: null }).length, 1));
test('what would stop the show is told apart from what is only good to know', () => {
  const g = good(); g.engine = { ...g.engine, card: null, outs: [], usual: '' }; g.screens.now.wall = null; g.computer.battery = true;
  g.checks = [{ id: 'updates', title: 'No updates', ok: false, detail: 'x' }, { id: 'network', title: 'No network', ok: false }];
  const got = ready({ ...g, settings: { ...g.settings, keepNetwork: true } });
  assert.deepEqual(got.map((x) => [x.level, x.where]), [['stop', 'sound'], ['look', 'screens'], ['stop', 'pedal'], ['stop', 'computer'], ['stop', 'computer']]);
});
test('Windows is no worry until somebody runs the check, and then what it found counts', () => {
  assert.deepEqual(ready({ ...good(), checks: null, programs: null }), []);
  const got = ready({ ...good(), programs: [{ title: 'TeamViewer', level: 'stop', why: 'x' }, { title: 'Odd', level: 'look', why: 'y' }, { title: 'Realtek', level: 'fine', why: 'z' }] });
  assert.deepEqual(got.map((x) => [x.level, x.where]), [['stop', 'programs'], ['look', 'programs']]);
});
test('the card Windows dings on is pointed at', () => { const g = good(); g.engine.usual = 'USB Audio'; assert.match(ready(g)[0].text, /ding/); });
