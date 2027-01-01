// Asking the GX-100 who it is and which memory it is on. Pure.
// A memory is selected the same way it is read: a write (DT1) of the number, then asked back.
// From Roland's GX-100 MIDI Implementation: model 00 00 00 00 0B, family 0B 04, request RQ1 (11),
// answer DT1 (12), address and size of four bytes, sum of 128. The memory number (0-299) lies at the
// very start of the system block, one hexadecimal digit a byte.
const MODEL = [0, 0, 0, 0, 0x0b];
const DEVICE = 0x10;                 // the same as gx100's contract/gx100.json
export const WHO = [0xf0, 0x7e, 0x7f, 0x06, 0x01, 0xf7];
export const isGx100 = (b) => b[0] === 0xf0 && b[1] === 0x7e && b[3] === 0x06 && b[4] === 0x02 && b[5] === 0x41 && b[6] === 0x0b && b[7] === 0x04;
export const sum = (bytes) => (128 - (bytes.reduce((a, b) => a + b, 0) % 128)) % 128;
const ASK = [0, 0, 0, 0, 0, 0, 0, 4];
export const WHERE = [0xf0, 0x41, DEVICE, ...MODEL, 0x11, ...ASK, sum(ASK), 0xf7];
/** The message that puts the pedal on memory `n` (0-299): any memory, whatever screen it shows,
 *  and never a Bank Select (CC 0, CC 32): after that pair it stopped answering until power off. */
export function select(n) {
  const body = [0, 0, 0, 0, (n >> 12) & 15, (n >> 8) & 15, (n >> 4) & 15, n & 15];
  return [0xf0, 0x41, DEVICE, ...MODEL, 0x12, ...body, sum(body), 0xf7];
}
/** Put the pedal on `n` and ask whether it went; once more if it did not. 'ok', 'wrong', 'unheard'
 *  (it says nothing back: no way to know) or null when a newer change has taken over. */
export async function change(n, { send, ask, wait, current = () => true }) {
  for (let tries = 0; tries < 2; tries += 1) {
    send(select(n));
    await wait(60);
    if (!current()) return null;
    const at = await ask();
    if (!current()) return null;
    if (at === null) return 'unheard';
    if (at === n) return 'ok';
  }
  return 'wrong';
}
/** The memory in an answer to WHERE, or null when the message is something else. */
export function where(b) {
  if (b[0] !== 0xf0 || b[1] !== 0x41 || MODEL.some((m, i) => b[3 + i] !== m) || b[8] !== 0x12 || b.slice(9, 13).some(Boolean) || b.length !== 19) return null;
  const n = b.slice(13, 17); if (sum([...b.slice(9, 17)]) !== b[17] || n.some((x) => x > 15)) return null;
  const at = n.reduce((a, x) => a * 16 + x, 0); return at < 300 ? at : null;
}
/** `U02-3` is 6, `P01-1` is 200; null for no memory of a GX-100. */
export function number(name) {
  const m = /^([UP])(\d\d)-([1-4])$/.exec(name || ''); if (!m) return null;
  const n = (Number(m[2]) - 1) * 4 + Number(m[3]) - 1; const most = m[1] === 'U' ? 200 : 100;
  return n >= 0 && n < most ? n + (m[1] === 'P' ? 200 : 0) : null;
}
export const memory = (n) => { const [l, i] = n < 200 ? ['U', n] : ['P', n - 200]; return `${l}${String(Math.floor(i / 4) + 1).padStart(2, '0')}-${(i % 4) + 1}`; };
