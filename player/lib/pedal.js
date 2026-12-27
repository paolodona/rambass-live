// Asking the GX-100 who it is and which memory it is on. Pure.
// From Roland's GX-100 MIDI Implementation: model 00 00 00 00 0B, family 0B 04, request RQ1 (11),
// answer DT1 (12), address and size of four bytes, sum of 128. The memory number (0-299) lies at the
// very start of the system block, one hexadecimal digit a byte.
const MODEL = [0, 0, 0, 0, 0x0b];
export const WHO = [0xf0, 0x7e, 0x7f, 0x06, 0x01, 0xf7];
export const isGx100 = (b) => b[0] === 0xf0 && b[1] === 0x7e && b[3] === 0x06 && b[4] === 0x02 && b[5] === 0x41 && b[6] === 0x0b && b[7] === 0x04;
export const sum = (bytes) => (128 - (bytes.reduce((a, b) => a + b, 0) % 128)) % 128;
const ASK = [0, 0, 0, 0, 0, 0, 0, 4];
export const WHERE = [0xf0, 0x41, 0x7f, ...MODEL, 0x11, ...ASK, sum(ASK), 0xf7];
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
