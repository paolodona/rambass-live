import test from 'node:test';
import assert from 'node:assert/strict';
import { isGx100, memory, number, sum, WHERE, where } from '../lib/pedal.js';
import { machine, tried } from '../lib/facts.js';

const settings = { sound: { label: 'USB Audio' }, pedalOut: 'GX-100', pedalIn: 'GX-100', foot: { key: 'x' } };
const good = () => ({ seconds: 12, gaps: 0, lost: 0, stood: false, card: 'USB Audio', usual: 'HDMI', channels: 2, latency: 0.02, wants: true, input: true, taps: 1, pedal: { there: true, who: true, last: 'U01-1', changes: [{ want: 'U01-1', got: 'U01-1' }] } });
const fit = () => ({ wireless: [], airplane: true, bluetoothInput: false, freeMemory: 9000, paging: 0, pageFile: true, diskBusy: 1, badDisks: [], spinning: false, throttled: 100, fastStart: false, days: 0.2, usbSleep: 0, badDevices: [], background: false, startup: [] });
const bad = (list) => list.filter((l) => l.level !== 'ok').map((l) => [l.id, l.level]);

test('memories and their numbers', () => {
  assert.deepEqual(['U01-1', 'U02-3', 'U50-4', 'P01-1', 'P25-4', 'U51-1', 'X'].map(number), [0, 6, 199, 200, 299, null, null]);
  for (const n of [0, 6, 199, 200, 299]) assert.equal(number(memory(n)), n);
});
test('the pedal says where it is', () => {
  const answer = (n) => { const body = [0, 0, 0, 0, n >> 12, (n >> 8) & 15, (n >> 4) & 15, n & 15]; return [0xf0, 0x41, 0x10, 0, 0, 0, 0, 0x0b, 0x12, ...body, sum(body), 0xf7]; };
  assert.equal(where(answer(6)), 6); assert.equal(where(answer(299)), 299); assert.equal(where(answer(300)), null);
  const spoilt = answer(6); spoilt[17] ^= 1; assert.equal(where(spoilt), null); assert.equal(where([0xb0, 80, 127]), null);
  assert.equal(WHERE.at(-2), 124); assert.ok(isGx100([0xf0, 0x7e, 0x10, 6, 2, 0x41, 0x0b, 4, 0, 0, 0, 0, 2, 0, 0xf7]));
});
test('all well: nothing to put right', () => { assert.deepEqual(bad(tried(good(), settings)), []); assert.deepEqual(bad(machine(fit())), []); });
test('gaps, a wrong memory, and a pedal that keeps quiet', () => {
  assert.deepEqual(bad(tried({ ...good(), gaps: 3, lost: 0.03 }, settings)), [['gaps', 'stop']]);
  const pedal = (got) => ({ there: true, who: true, last: 'U01-1', changes: [{ want: 'U02-1', got }] });
  assert.deepEqual(bad(tried({ ...good(), pedal: pedal('U09-1') }, settings)), [['changes', 'stop']]);
  assert.deepEqual(bad(tried({ ...good(), pedal: pedal(null) }, settings)), [['changes', 'look']]);
  assert.deepEqual(bad(tried({ ...good(), pedal: { there: false, changes: [] } }, settings)), [['pedal', 'stop']]);
  assert.equal(tried(null)[0].level, 'stop');
});
test('wireless counts unless it is wanted; airplane mode is as good as no radio', () => {
  const on = { ...fit(), wireless: ['Wi-Fi (Wi-Fi)'], airplane: false };
  assert.deepEqual(bad(machine(on)), [['airplane', 'stop']]); assert.deepEqual(bad(machine(on, { keepNetwork: true })), []); assert.deepEqual(bad(machine({ ...on, airplane: true })), []);
});
test('memory, disk, heat and what comes back at a restart', () => {
  const got = bad(machine({ ...fit(), freeMemory: 700, paging: 900, diskBusy: 80, throttled: 60, fastStart: true, days: 9, usbSleep: 2, startup: ['Teams'] }));
  assert.deepEqual(got, [['memory', 'stop'], ['paging', 'stop'], ['disk', 'stop'], ['heat', 'stop'], ['faststart', 'look'], ['restart2', 'look'], ['usb', 'look'], ['startup', 'look']]);
});
test('programs starting read from the disk too: that is only trouble when memory is short', () => { assert.deepEqual(bad(machine({ ...fit(), paging: 900 })), []); });
test('a sound card fed through a hub', () => { assert.deepEqual(bad(machine({ ...fit(), onHub: true })), [['hub', 'look']]); });
