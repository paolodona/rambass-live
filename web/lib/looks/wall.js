// The screen behind the band, drawn: one function of a song and a time. The site's preview and
// Ramba Player on stage are meant to call this same file.
import { W, H, TAU, rnd, clamp, settle, rect, disc, at, label } from './draw.js';
import { SCENES } from './scenes.js';
import { ENTRANCES } from './entrances.js';
import { lookFor } from './songs.js';

export function lineAt(lines, t) {
  let up = null;
  for (const l of lines) if (l.start <= t && t < l.end) up = l;
  return up;
}

/** Words into rows that fit, shrinking the letters until they all do. */
export function rowsFor(text, size, measure, maxW, maxH) {
  const words = text.split(/\s+/).filter(Boolean);
  for (;;) {
    const rows = [];
    let row = '';
    for (const w of words) {
      const next = row ? `${row} ${w}` : w;
      if (row && measure(next, size) > maxW) { rows.push(row); row = w; } else row = next;
    }
    rows.push(row);
    if (size <= 40 || (rows.length * size * 1.12 <= maxH && rows.every((r) => measure(r, size) <= maxW))) return { rows, size };
    size -= 6;
  }
}

/** The place of a word in the queue to arrive: a long line does not take longer than a short one. */
export const staggered = (k, n) => k * Math.min(1, 6 / Math.max(1, n));

function words(g, text, { font, size, fill, edge, shadow, y = H / 2, maxW = 1080, maxH = 430, move }) {
  const set = (s) => { g.font = `${s}px "${font}"`; };
  const L = rowsFor(text, size, (s, n) => { set(n); return g.measureText(s).width; }, maxW, maxH);
  set(L.size); g.textBaseline = 'middle'; g.textAlign = 'left'; g.lineJoin = 'round';
  let k = 0;
  L.rows.forEach((row, r) => {
    const parts = row.split(' ');
    const space = g.measureText(' ').width;
    const widths = parts.map((w) => g.measureText(w).width);
    let x = W / 2 - (widths.reduce((a, b) => a + b, 0) + space * (parts.length - 1)) / 2;
    const top = y + (r - (L.rows.length - 1) / 2) * L.size * 1.12;
    parts.forEach((w, j) => {
      const m = move?.(k++) || {};
      g.save();
      g.globalAlpha = m.alpha ?? 1;
      g.translate(x + widths[j] / 2 + (m.dx || 0), top + (m.dy || 0)); g.rotate(m.rot || 0); g.scale(m.scale ?? 1, m.scale ?? 1);
      if (shadow) { g.fillStyle = shadow; g.fillText(w, -widths[j] / 2 + L.size * 0.07, L.size * 0.08); }
      if (edge) { g.strokeStyle = edge; g.lineWidth = L.size * 0.16; g.strokeText(w, -widths[j] / 2, 0); }
      g.fillStyle = fill; g.fillText(w, -widths[j] / 2, 0);
      g.restore();
      x += widths[j] + space;
    });
  });
  return L;
}

const EFFECTS = {
  confetti(g, { age }) {
    const d = Math.min(age, 2);
    for (let k = 0; k < 90; k++) {
      const a = rnd(k) * TAU; const v = 250 + rnd(k + 1) * 650;
      at(g, W / 2 + Math.cos(a) * v * d, H / 2 + Math.sin(a) * v * d * 0.6 + 260 * d * d, () => rect(g, -14, -4, 28, 8, ['#ff4fa3', '#ffd400', '#37d6ff', '#fff', '#7cff6b'][k % 5]), { rot: a + age * 6 });
    }
  },
  moon(g, { age }) { const e = clamp(age / 3); disc(g, 1090, 330 - 220 * e, 80, '#fff3b0'); disc(g, 1118, 312 - 220 * e, 66, '#2b1148dd'); },
  flash(g, { age }) { rect(g, 0, 0, W, H, `rgba(255,255,255,${0.5 * Math.exp(-age * 7)})`); },
  hearts(g, { age }) { for (let k = 0; k < 18; k++) label(g, '♥', rnd(k) * W, H + 60 - age * (180 + rnd(k + 1) * 260), 50 + rnd(k + 2) * 60, 'anton', '#ff4d6d'); },
  notes(g, { age }) { for (let k = 0; k < 14; k++) label(g, k % 2 ? '♪' : '♫', rnd(k) * W + Math.sin(age * 3 + k) * 30, H + 40 - age * (160 + rnd(k + 1) * 200), 70, 'anton', '#ffe066'); },
  bubbles(g, { age }) { for (let k = 0; k < 40; k++) disc(g, rnd(k) * W, H + 40 - age * (150 + rnd(k + 1) * 350), 6 + rnd(k + 2) * 22, '#ffffff55'); },
};

/** What the words of a line ask for. Matched on the words, so retiming a line keeps its effect. */
function asked(look, line) {
  const out = new Set();
  for (const [words_, effect] of look.on || []) if (line && words_.test(line.text)) out.add(effect);
  return out;
}

const shouted = (text) => text === text.toUpperCase() && /[A-ZÀ-Ù]{4,}/.test(text);

export function drawWall(g, song, t) {
  const look = lookFor(song.ref);
  const p = look.palette;
  const beat = (t * song.bpm) / 60;
  const line = lineAt(song.lines, t);
  const i = line ? song.lines.indexOf(line) : -1;
  const age = line ? t - line.start : 0;
  const fx = asked(look, line);
  const section = !!(line && look.chorus?.test(line.text));
  const colours = section ? look.chorusPalette || p : p;

  g.save();
  g.clearRect(0, 0, W, H);
  SCENES[look.scene](g, { t, beat, p: colours, section, brum: fx.has('shake') });

  if (t < song.countIn || !song.lines.length) {
    rect(g, 0, 0, W, H, '#0004');
    words(g, song.title, { font: look.font, size: Math.round(190 * look.size), fill: p[3], edge: p[4], shadow: '#0008', move: (k) => ({ scale: settle((t - k * 0.1) / 0.4) }) });
    words(g, 'RAMBA S.S.', { font: 'bangers', size: 54, fill: '#ffd400', edge: '#111', y: H * 0.84 });
  } else if (line) {
    for (const name of fx) EFFECTS[name]?.(g, { age });
    const shout = shouted(line.text);
    const size = Math.round((shout ? 200 : 145) * look.size);
    const enter = ENTRANCES[shout ? 'slam' : look.entrance];
    const shake = fx.has('shake') ? 9 : 0;
    const count = line.text.split(/\s+/).filter(Boolean).length;
    const named = look.named?.[0].test(line.text);
    // A soft band behind the words: any backdrop stays readable from the back of the room.
    const plate = rect.bind(null, g, 0, H / 2 - 190, W, 380);
    plate(look.plate || '#00000030');
    words(g, line.text, {
      maxW: look.width, font: named ? look.named[1] : look.font, size: named ? size * 1.3 : size, fill: section && look.chorusInk ? look.chorusInk : p[3], edge: p[4], shadow: '#0008',
      move: (k) => {
        const m = enter({ age, k: look.entrance === 'type' ? k : staggered(k, count), i, t, beat });
        return { ...m, dx: (m.dx || 0) + Math.sin(t * 70 + k * 9) * shake, dy: (m.dy || 0) + Math.cos(t * 55 + k) * shake, rot: (m.rot || 0) + (shout ? -0.04 : 0) };
      },
    });
    if (look.tag) look.tag(g, { song, line, i });
  }
  g.restore();
}
