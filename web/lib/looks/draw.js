// Small things every scene draws with. Nothing here reads a clock or a random number: a frame
// is a function of the time in the song, so the preview, the stage and a film agree.
export const W = 1280;
export const H = 720;
export const TAU = Math.PI * 2;

/** A number from 0 to 1 that is always the same for the same i. */
export const rnd = (i) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
export const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
/** 0 to 1 with an overshoot at the end. */
export const back = (v) => { const x = clamp(v); return 1 + 3.2 * (x - 1) ** 3 + 2.2 * (x - 1) ** 2; };
/** The same for words: under 2% past their place, so they can be read as they land. */
export const settle = (v) => { const x = clamp(v); return 1 + 1.7 * (x - 1) ** 3 + 0.7 * (x - 1) ** 2; };
export const mod = (v, n) => ((v % n) + n) % n;
/** 1 on the beat, gone before the next. */
export const hit = (beat, sharp = 5) => Math.exp(-sharp * mod(beat, 1));

export function rect(g, x, y, w, h, fill) { g.fillStyle = fill; g.fillRect(x, y, w, h); }
export function disc(g, x, y, r, fill) { g.fillStyle = fill; g.beginPath(); g.arc(x, y, Math.max(0, r), 0, TAU); g.fill(); }
export function poly(g, points, fill) {
  g.fillStyle = fill; g.beginPath();
  points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  g.closePath(); g.fill();
}
export function sky(g, top, bottom) {
  const shade = g.createLinearGradient(0, 0, 0, H); shade.addColorStop(0, top); shade.addColorStop(1, bottom);
  rect(g, 0, 0, W, H, shade);
}
export function at(g, x, y, what, { rot = 0, scale = 1 } = {}) {
  g.save(); g.translate(x, y); g.rotate(rot); g.scale(scale, scale); what(); g.restore();
}
export function label(g, text, x, y, size, font, fill) {
  g.font = `${size}px "${font}"`; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillStyle = fill; g.fillText(text, x, y);
}
