import test from 'node:test';
import assert from 'node:assert/strict';
import { keepQueue } from '../editors/drums-saves.js';
import { copyPick } from '../editors/drums-model.js';

/** A server that refuses a change made on an older version, as the real one does. */
function server({ fail = 0 } = {}) {
  const it = { version: 0, kept: new Set(), sent: [], failed: null, overs: [] };
  it.queue = keepQueue({
    kept: (bar) => it.kept.has(bar),
    changed() {},
    over: (saved) => it.overs.push(saved),
    failed: (err, bars) => { it.failed = { err, bars }; },
    async send(bar, { keep }) {
      const base = it.version;
      await new Promise((done) => setTimeout(done, 2));
      if (base !== it.version) throw new Error('conflict');
      if (bar === fail) throw new Error('offline');
      it.version += 1; it.sent.push([bar, keep]);
      if (keep) it.kept.add(bar); else it.kept.delete(bar);
    },
  });
  return it;
}

test('bars pressed one after the other are all saved, in that order', async () => {
  const s = server();
  for (const bar of [100, 101, 102, 103]) s.queue.ask(bar, true);
  assert.equal(s.queue.size, 4);
  assert.equal(await s.queue.idle(), true);
  assert.deepEqual(s.sent.map(([bar]) => bar), [100, 101, 102, 103]);
  assert.equal(s.queue.size, 0);
  assert.deepEqual(s.overs, [true]);
});

test('a bar pressed twice ends up as it was pressed last', async () => {
  const s = server();
  s.queue.ask(1, true); s.queue.ask(2, true);
  s.queue.ask(2, false);   // still waiting: nothing to send
  s.queue.ask(1, false);   // on its way: sent again
  await s.queue.idle();
  assert.deepEqual(s.sent, [[1, true], [1, false]]);
});

test('when one cannot be saved, it and the ones behind it are named and the line starts again', async () => {
  const s = server({ fail: 2 });
  for (const bar of [1, 2, 3]) s.queue.ask(bar, true);
  assert.equal(await s.queue.idle(), false);
  assert.deepEqual(s.failed.bars, [2, 3]);
  assert.equal(await s.queue.ask(4, true), true);
  assert.deepEqual([...s.kept], [1, 4]);
});

test('a loop selection fills in the bar to copy and the one after it', () => {
  const section = { start: 10, duration: 8, bars: [{ bar: 115, start: 10 }, { bar: 116, start: 12 }, { bar: 117, start: 14 }, { bar: 118, start: 16 }] };
  const song = [115, 116, 117, 118];
  assert.deepEqual(copyPick(section, { from: 0.25, to: 0.5 }, song), { from: 116, to: 117 });
  assert.deepEqual(copyPick(section, { from: 0.4, to: 0.9 }, song), { from: 116, to: 117 });
  assert.deepEqual(copyPick(section, { from: 0.75, to: 1 }, song), { from: 118, to: 0 });
});
