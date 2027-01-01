import test from 'node:test';
import assert from 'node:assert/strict';
import { BRIDGE_URL, code, forget, pair, tryOnPedal } from '../lib/bridge.js';

function fake(answer) {
  const sent = [];
  class Socket {
    constructor(url) { assert.equal(url, BRIDGE_URL); queueMicrotask(() => this.onopen()); }
    say(m) { queueMicrotask(() => this.onmessage({ data: JSON.stringify(m) })); }
    send(raw) { const m = JSON.parse(raw); sent.push(m); answer(m, this); }
    close() {}
  }
  return { Socket, sent };
}

test('a try says hello, selects the memory and waits for the answer', async () => {
  const { Socket, sent } = fake((m, ws) => ws.say(m.type === 'hello' ? { type: 'status' } : { type: 'result', id: m.id, ok: true }));
  await tryOnPedal('U40-2', { Socket, token: 'abc' });
  assert.deepEqual(sent, [{ type: 'hello', token: 'abc' }, { type: 'select', memory: 'U40-2', id: 'try' }]);
});

test('a refusal and a wrong code are said in words', async () => {
  const refused = fake((m, ws) => ws.say(m.type === 'hello' ? { type: 'status' } : { type: 'result', id: 'try', ok: false, error: { code: 'not_allowed' } }));
  await assert.rejects(tryOnPedal('U01-1', { Socket: refused.Socket, token: 'abc' }), /switched off in the Bridge/);
  const wrong = fake((_m, ws) => queueMicrotask(() => ws.onclose({ code: 4001 })));
  await assert.rejects(tryOnPedal('U01-1', { Socket: wrong.Socket, token: 'no' }), /pairing code/);
});

test('the code is kept on this computer only', () => {
  const items = new Map(); const storage = { getItem: (k) => items.get(k) ?? null, setItem: (k, v) => items.set(k, v), removeItem: (k) => items.delete(k) };
  assert.equal(code(storage), '');
  pair(' abc ', storage); assert.equal(code(storage), 'abc');
  forget(storage); assert.equal(code(storage), '');
});
