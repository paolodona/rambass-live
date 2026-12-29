import test from 'node:test';
import assert from 'node:assert/strict';
import { wheelMove } from '../lib/wheel.js';

const turn = (more) => ({ deltaX: 0, deltaY: 0, deltaMode: 0, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...more });

test('ctrl and the wheel zoom: forward is closer, back is further, by as much each way', () => {
  const closer = wheelMove(turn({ ctrlKey: true, deltaY: -100 }), 1000).zoom;
  const further = wheelMove(turn({ ctrlKey: true, deltaY: 100 }), 1000).zoom;
  assert.ok(closer > 1.3 && closer < 1.7);
  assert.ok(Math.abs(closer * further - 1) < 1e-9);
});

test('alt and the wheel slide along, a part of what is in view for each notch', () => {
  assert.deepEqual(wheelMove(turn({ altKey: true, deltaY: 100 }), 1000), { slide: 150 });
  assert.deepEqual(wheelMove(turn({ altKey: true, deltaY: -100 }), 1000), { slide: -150 });
  assert.deepEqual(wheelMove(turn({ shiftKey: true, deltaX: 100 }), 1000), { slide: 150 }, 'some browsers turn the wheel sideways themselves');
});

test('a wheel that counts in lines moves like one that counts in pixels', () => {
  assert.deepEqual(wheelMove(turn({ altKey: true, deltaY: 3, deltaMode: 1 }), 1000), { slide: 150 });
});

test('the wheel alone is left to the page', () => {
  assert.equal(wheelMove(turn({ deltaY: 100 }), 1000), null);
});
