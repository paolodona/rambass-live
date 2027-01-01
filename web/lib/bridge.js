// "Try it on the pedal": the GX-100 Bridge on this computer (gx100 docs/18), protocol
// gx100-bridge/1. One connection per try, and none at all until its pairing code is pasted here.
export const BRIDGE_URL = 'ws://127.0.0.1:8137';
const KEY = 'rambass.bridgeCode';

const SAID = {
  not_allowed: 'Patch changes are switched off in the Bridge. Turn them on in its window.',
  no_pedal: 'The Bridge cannot find the pedal.',
  busy: 'The pedal is in use by something else.',
};
const store = () => { try { return globalThis.localStorage || null; } catch { return null; } };
export const code = (storage = store()) => (storage?.getItem(KEY) || '').trim();
export const pair = (value, storage = store()) => storage?.setItem(KEY, String(value).trim());
export const forget = (storage = store()) => storage?.removeItem(KEY);

// The first time, Chrome asks whether this page may reach this computer: hence the long wait.
/** Put the pedal on `memory`. Resolves when it has; rejects with a sentence for the screen. */
export function tryOnPedal(memory, { Socket = globalThis.WebSocket, token = code(), wait = 30_000 } = {}) {
  return new Promise((done, fail) => {
    let ws; let over = false;
    const end = (error) => {
      if (over) return;
      over = true; clearTimeout(late); ws?.close();
      if (error) fail(new Error(error)); else done();
    };
    const late = setTimeout(() => end('The Bridge did not answer.'), wait);
    try { ws = new Socket(BRIDGE_URL); } catch { end('The Bridge cannot be reached from this page.'); return; }
    let asked = false;
    ws.onopen = () => ws.send(JSON.stringify({ type: 'hello', token }));
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === 'status' && !asked) { asked = true; ws.send(JSON.stringify({ type: 'select', memory, id: 'try' })); }
      if (m.type === 'result' && m.id === 'try') end(m.ok ? null : SAID[m.error?.code] || 'The pedal did not change.');
    };
    ws.onclose = (e) => end(e?.code === 4001 ? 'The Bridge refused the pairing code. Forget it and paste it again.' : 'No Bridge: start it on this computer, and if the browser asks about the local network, say yes.');
  });
}
