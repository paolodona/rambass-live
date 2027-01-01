// What is behind the words. `p` is the song's palette: [back, second, accent, ink, edge].
// The middle of the screen stays calm: that is where the words go.
import { W, H, TAU, rnd, clamp, back, mod, hit, rect, disc, poly, sky, at, label } from './draw.js';

const each = (n, what) => { for (let k = 0; k < n; k++) what(k); };
const skyline = (g, seed, base, fill, lit, beat) => each(16, (k) => {
  const w = 90; const top = base - 70 - rnd(k + seed) * 190;
  rect(g, k * w - 40, top, w - 6, H - top, fill);
  each(8, (j) => { if (rnd(k * 31 + j + seed + Math.floor(beat / 4)) > 0.55) rect(g, k * w - 24 + (j % 2) * 34, top + 18 + Math.floor(j / 2) * 34, 18, 16, lit); });
});
const waves = (g, t, y, fill, amp = 26, speed = 1) => {
  const pts = [[0, H]];
  for (let x = 0; x <= W; x += 40) pts.push([x, y + Math.sin(x / 120 + t * speed) * amp]);
  pts.push([W, H]); poly(g, pts, fill);
};
const person = (g, x, y, fill, step) => {
  disc(g, x, y - 92, 20, fill); rect(g, x - 20, y - 70, 40, 46, fill);
  rect(g, x - 18 + step, y - 26, 12, 26, fill); rect(g, x + 6 - step, y - 26, 12, 26, fill);
};
const heart = (g, x, y, r, fill) => {
  disc(g, x - r / 2, y, r / 2 + 1, fill); disc(g, x + r / 2, y, r / 2 + 1, fill);
  poly(g, [[x - r, y + r * 0.15], [x, y + r * 1.25], [x + r, y + r * 0.15]], fill);
};
const star = (g, x, y, r, fill, turn = 0) => poly(g, Array.from({ length: 10 }, (_, k) => {
  const a = turn + (k * TAU) / 10; const d = k % 2 ? r * 0.45 : r;
  return [x + Math.sin(a) * d, y - Math.cos(a) * d];
}), fill);
const rays = (g, x, y, n, fill, turn) => each(n, (k) => {
  g.fillStyle = fill; g.beginPath(); g.moveTo(x, y);
  g.arc(x, y, 1500, turn + (k * TAU) / n, turn + (k * TAU) / n + TAU / n / 2); g.fill();
});
const rings = (g, x, y, beat, stroke, n = 6) => each(n, (k) => {
  const r = mod(beat / 4 + k / n, 1) * 820;
  g.strokeStyle = stroke; g.lineWidth = 4 + 14 * (1 - r / 820); g.beginPath(); g.arc(x, y, r, 0, TAU); g.stroke();
});

export const SCENES = {
  sunburst(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]); rays(g, W / 2, H * 0.62, 9, p[1], beat * 0.07);
    each(16, (k) => {
      const x = mod(rnd(k) * W + t * 18 * (k % 3 + 1), W + 100) - 50; const y = k % 2 ? 40 + rnd(k + 9) * 120 : H - 150 + rnd(k + 3) * 120;
      disc(g, x, y, (10 + rnd(k + 5) * 22) * (1 + 0.18 * hit(beat, 6)), k % 3 ? '#ffffff88' : p[2]);
    });
  },
  bakery(g, { t, beat, p }) {
    sky(g, p[0], p[1]);
    for (let x = 0; x < W; x += 80) for (let y = 0; y < 3; y++) rect(g, x, H - 150 + y * 50, 80, 50, (x / 80 + y) % 2 ? p[2] : '#ffe9dc');
    each(6, (k) => at(g, 90 + k * 220, H - 150 - Math.abs(Math.sin((beat + k * 0.5) * Math.PI)) * 26, () => {
      poly(g, [[-60, 0], [60, 0], [60, -55], [-60, -80]], '#4a1c10'); rect(g, -60, -45, 120, 9, '#ff9f1c'); disc(g, -20, -80, 14, p[2]);
    }));
    g.fillStyle = '#170603'; g.beginPath(); g.moveTo(0, 0);
    each(16, (k) => { const x = k * 80; const d = 40 + rnd(k) * 70 + Math.sin(t * 0.8 + k * 2) * 18; g.lineTo(x, 34); g.bezierCurveTo(x + 14, 34, x + 14, 34 + d, x + 36, 34 + d); g.bezierCurveTo(x + 58, 34 + d, x + 54, 34, x + 80, 34); });
    g.lineTo(W, 0); g.fill();
  },
  vanroad(g, { t, beat, p, brum }) {
    rect(g, 0, 0, W, H, p[0]);
    ['#6d1b7b', '#b5179e', '#f3722c', '#f9a620', '#ffd23f'].forEach((f, k) => {
      g.strokeStyle = f; g.lineWidth = 54; g.beginPath();
      for (let x = -20; x <= W + 20; x += 20) { const y = 120 + k * 54 + Math.sin(x / 230 + beat * 0.8) * 90; if (x < 0) g.moveTo(x, y); else g.lineTo(x, y); }
      g.stroke();
    });
    rect(g, 0, 0, W, H, `${p[0]}55`);
    rect(g, 0, H - 80, W, 80, '#1a0b2c'); each(9, (k) => rect(g, mod(k * 170 - t * 260, 1530) - 100, H - 42, 90, 8, p[2]));
    at(g, 260 + Math.sin(t * 0.35) * 120, H - 78 + Math.sin(beat * TAU * (brum ? 4 : 1)) * (brum ? 7 : 3), () => {
      rect(g, -150, -150, 300, 130, '#fff4d6'); rect(g, -150, -80, 300, 60, '#e85d04');
      each(3, (k) => rect(g, -120 + k * 80, -132, 66, 44, '#7ee0ff'));
      disc(g, 134, -62, 10, p[2]); for (const x of [-90, 92]) { disc(g, x, -16, 34, '#111'); disc(g, x, -16, 13, '#ccc'); }
      if (brum) each(6, (k) => { const q = mod(t * 1.6 + k / 6, 1); disc(g, -170 - q * 160, -40 - q * 50, 10 + q * 34, `rgba(240,240,240,${0.7 * (1 - q)})`); });
    });
  },
  gears(g, { beat, p }) {
    rect(g, 0, 0, W, H, p[0]); rect(g, 0, 0, W, H, `rgba(160,0,0,${0.4 * Math.exp(-5 * mod(beat / 2, 2))})`);
    const step = Math.floor(beat / 2) + back(mod(beat / 2, 1) / 0.2);
    [[180, 560, 230, 14, 1], [1120, 170, 270, 18, -1], [1010, 640, 140, 10, 1]].forEach(([x, y, r, n, d]) => at(g, x, y, () => {
      each(n, () => { g.rotate(TAU / n); rect(g, -r * 0.09, -r * 1.18, r * 0.18, r * 0.25, p[1]); });
      disc(g, 0, 0, r, p[1]); disc(g, 0, 0, r * 0.55, '#120305');
    }, { rot: (step * d * TAU) / n }));
  },
  fax(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    const y = H - 110 - Math.min(t * 600, 560); rect(g, 150, y, 980, H, p[1]);
    each(22, (k) => { disc(g, 175, y + 30 + k * 34, 7, p[0]); disc(g, 1105, y + 30 + k * 34, 7, p[0]); });
    g.font = '30px "specialelite"'; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillStyle = '#555';
    g.fillText('FAX → RAMBA S.S.      PAG. 1/1', 220, y + 45);
    rect(g, 110, H - 90, 1060, 90, '#11191d'); disc(g, 1110, H - 45, 12, mod(beat, 2) < 1 ? p[2] : '#1c4a28');
  },
  // A porcelain-doll shop: striped paper, shelves of hearts, one of them cracked.
  dollshop(g, { beat, p }) {
    rect(g, 0, 0, W, H, p[0]); each(16, (k) => rect(g, k * 84, 0, 40, H, p[1]));
    rect(g, 0, 90, W, 14, '#7a4a3a'); rect(g, 0, H - 110, W, 14, '#7a4a3a');
    each(12, (k) => {
      const y = k % 2 ? 45 : H - 165; const x = 60 + Math.floor(k / 2) * 230;
      heart(g, x, y, 34 * (1 + 0.15 * hit(beat + k / 2, 6)), p[2]);
      if (k === 5) poly(g, [[x - 4, y - 14], [x + 9, y + 10], [x - 6, y + 18], [x + 2, y + 42], [x - 14, y + 16], [x, y + 8]], p[0]);
    });
  },
  // A telly shopping channel: star-shaped price stickers and a large brown airship.
  teleshop(g, { t, beat, p }) {
    sky(g, p[0], p[1]); rays(g, W / 2, H / 2, 20, '#ffffff22', -beat * 0.05);
    at(g, mod(t * 45, W + 500) - 250, 110 + Math.sin(t) * 12, () => {
      g.save(); g.scale(2.2, 1); disc(g, 0, 0, 62, '#8a5a2b'); g.restore(); rect(g, -40, 55, 80, 30, '#5c3a1a'); poly(g, [[-125, 0], [-185, -55], [-185, 55]], '#5c3a1a');
    });
    [[130, H - 120, 'SOLO'], [W - 130, H - 120, '6 SEC!'], [W - 140, 250, 'NEW']].forEach(([x, y, say], k) => {
      star(g, x, y, 105 * (1 + 0.1 * hit(beat + k / 3)), p[2], beat * 0.3); label(g, say, x, y, 36, 'bangers', '#b00020');
    });
    rect(g, 0, H - 36, W, 36, '#101010'); label(g, 'ORDINA SUBITO  •  ORDINA SUBITO  •  ORDINA SUBITO', mod(-t * 90, 400) + 400, H - 17, 24, 'anton', '#fff');
  },
  // An old mobile's green screen, filling up with texts.
  phone(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    for (let y = 0; y < H; y += 6) rect(g, 0, y, W, 2, '#00000022');
    each(4, (k) => rect(g, 40 + k * 22, 70 - k * 14, 14, 14 + k * 14, k <= mod(Math.floor(beat), 4) ? p[3] : p[1]));
    rect(g, W - 130, 44, 80, 36, p[3]); rect(g, W - 124, 50, 68, 24, p[0]); rect(g, W - 124, 50, 44, 24, p[3]);
    each(6, (k) => {
      const y = mod(H - (t * 40 + k * 150), H + 200) - 100; const x = k % 2 ? 40 : W - 250;
      rect(g, x, y, 210, 80, p[1]); label(g, ['TVB', 'C 6?', 'XKÉ', ':-)', 'TAT', 'NN'][k], x + 105, y + 42, 30, 'pressstart2p', p[0]);
    });
  },
  // Winter turning: snow that becomes petals, a low sun.
  winter(g, { t, beat, p, section }) {
    sky(g, p[0], p[1]); disc(g, W / 2, H + 40, 260 + 10 * hit(beat), `${p[2]}66`);
    each(70, (k) => {
      const y = mod(rnd(k) * H + t * (30 + rnd(k + 1) * 60), H + 20) - 10; const x = rnd(k + 2) * W + Math.sin(t + k) * 30;
      if (section) at(g, x, y, () => poly(g, [[-9, 0], [0, -6], [9, 0], [0, 6]], p[2]), { rot: t + k }); else disc(g, x, y, 2 + rnd(k + 3) * 5, '#ffffffbb');
    });
    waves(g, 0, H - 60, '#ffffff', 22, 0);
  },
  // Comic-book sky: printed dots, clouds, an aeroplane and speed lines.
  comic(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    for (let x = 0; x < W; x += 36) for (let y = 0; y < H; y += 36) disc(g, x, y, 2 + 6 * (y / H), p[1]);
    rays(g, W / 2, H / 2, 24, '#ffffff1f', beat * 0.03);
    each(5, (k) => { const x = mod(rnd(k) * W - t * (50 + k * 12), W + 300) - 150; const y = k < 3 ? 60 + k * 30 : H - 120 + (k % 2) * 40; for (const [dx, r] of [[-55, 38], [0, 56], [55, 40]]) disc(g, x + dx, y, r, '#fff'); });
    at(g, mod(t * 190, W + 700) - 200, H - 210 + Math.sin(t * 2) * 25, () => {
      each(3, (k) => rect(g, -260 + k * 20, -24 + k * 20, 120, 6, '#fff'));
      rect(g, -80, -18, 170, 36, p[2]); disc(g, 90, 0, 18, p[2]); poly(g, [[-10, 0], [40, 0], [-30, 80], [-60, 80]], p[4]); poly(g, [[-80, -18], [-55, -18], [-85, -65]], p[4]);
    });
  },
  // A grand piazza stage at the festival for the old: curtains, footlights, flowers.
  festival(g, { beat, p }) {
    sky(g, p[0], p[1]);
    for (const side of [0, 1]) each(5, (k) => { const x = side ? W - 40 - k * 40 : k * 40; poly(g, [[x, 0], [x + 40, 0], [x + 40 - (side ? -1 : 1) * 14 * k, H], [x - (side ? -1 : 1) * 14 * k, H]], k % 2 ? p[2] : '#6e0f1f'); });
    each(6, (k) => poly(g, [[200 + k * 176, 0], [140 + k * 176 + Math.sin(beat / 4 + k) * 90, H], [300 + k * 176 + Math.sin(beat / 4 + k) * 90, H]], '#fff3c414'));
    rect(g, 0, H - 70, W, 70, '#3b2416');
    each(17, (k) => { const x = 40 + k * 75; disc(g, x, H - 70, 12, mod(Math.floor(beat) + k, 2) ? '#fff3b0' : '#8a7a40'); each(5, (j) => disc(g, x + Math.cos((j * TAU) / 5) * 13, H - 30 + Math.sin((j * TAU) / 5) * 13, 10, k % 2 ? '#ff8fab' : '#ffd166')); disc(g, x, H - 30, 8, '#fff'); });
  },
  // A city at night: windows, a many-spired cathedral and a tram going by.
  milano(g, { t, beat, p }) {
    sky(g, p[0], p[1]); each(60, (k) => disc(g, rnd(k) * W, rnd(k + 1) * 330, 1.5 + hit(beat + k / 7), '#ffffffaa'));
    disc(g, 1100, 120, 52, '#fff3c4');
    skyline(g, 3, H - 60, p[2], '#ffd166', beat);
    each(11, (k) => { const h = 250 - Math.abs(k - 5) * 30; poly(g, [[470 + k * 34, H - 150], [482 + k * 34, H - 150 - h], [494 + k * 34, H - 150]], '#e8e2da'); });
    rect(g, 462, H - 160, 380, 120, '#e8e2da');
    const x = mod(t * 110, W + 500) - 380; rect(g, x, H - 100, 320, 74, '#f59f00'); each(5, (k) => rect(g, x + 18 + k * 60, H - 88, 40, 28, '#17202a')); for (const dx of [60, 260]) disc(g, x + dx, H - 22, 18, '#111');
  },
  // Confetti-bright party: bunting and clapping hands as dots keeping time.
  party(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    each(20, (k) => poly(g, [[k * 68, 40 + Math.sin(k / 3) * 14], [k * 68 + 60, 40 + Math.sin((k + 1) / 3) * 14], [k * 68 + 30, 112 + Math.sin(k / 3) * 14]], k % 3 ? p[2] : p[1]));
    each(12, (k) => { const x = 60 + k * 106; const s = hit(beat, 4); disc(g, x - 20 + s * 14, H - 70, 24, p[1]); disc(g, x + 20 - s * 14, H - 70, 24, p[2]); });
    each(40, (k) => rect(g, rnd(k) * W, mod(rnd(k + 1) * H + t * 70, H), 10, 5, p[k % 2 + 1]));
  },
  // Walk-on: a sunrise through the curtain.
  sunrise(g, { t, beat, p }) {
    sky(g, p[0], p[1]); const y = H - Math.min(260, t * 14);
    rays(g, W / 2, y, 16, '#ffffff1c', beat * 0.02); disc(g, W / 2, y, 150 + 6 * hit(beat), p[2]);
    waves(g, t, H - 120, p[4], 18, 0.5);
  },
  // Closing credits: a slow night of stars.
  starfield(g, { t, beat, p }) {
    sky(g, p[0], p[1]);
    each(110, (k) => { const z = mod(rnd(k) + t * 0.03, 1); disc(g, W / 2 + (rnd(k + 1) - 0.5) * W * (0.3 + z * 2), H / 2 + (rnd(k + 2) - 0.5) * H * (0.3 + z * 2), z * 3.5, '#ffffffcc'); });
    each(5, (k) => heart(g, 140 + k * 250, H - 90, 22 + 6 * hit(beat + k / 5), p[2]));
  },
  // A stone doorway that opens on another place.
  portal(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    each(9, (k) => { const r = mod(k / 9 + t * 0.07, 1); disc(g, W / 2, H / 2, (1 - r) * 520, k % 2 ? p[1] : p[2]); });
    disc(g, W / 2, H / 2, 210, `${p[0]}dd`);
    each(14, (k) => { const a = (k * TAU) / 14 + beat * 0.05; star(g, W / 2 + Math.cos(a) * 560, H / 2 + Math.sin(a) * 310, 18 + 8 * hit(beat + k / 14), p[3], a); });
  },
  // A night-time radio studio: the ON AIR sign, a tuning dial and two rows of level lamps.
  radio(g, { t, beat, p }) {
    sky(g, p[0], p[1]); rings(g, W - 120, 120, beat, '#ffffff18', 4);
    rect(g, 60, 50, 250, 82, mod(beat, 4) < 3 ? p[2] : '#5a1410'); label(g, 'ON AIR', 185, 93, 52, 'anton', '#fff');
    rect(g, 140, H - 110, 1000, 60, '#f5ead0'); each(41, (k) => rect(g, 160 + k * 24, H - 100, 3, k % 5 ? 16 : 30, '#3b2416'));
    rect(g, 200 + mod(t * 14, 880), H - 110, 7, 60, p[2]);
    for (const x of [30, W - 70]) each(14, (j) => rect(g, x, H - 60 - j * 30, 40, 22, j < 4 + 9 * rnd(Math.floor(beat * 2) + x) ? (j > 9 ? p[2] : p[3]) : '#ffffff18'));
  },
  // A blue mushroom village under the moon.
  mushrooms(g, { beat, p }) {
    sky(g, p[0], p[1]); disc(g, 180, 130, 70, '#fff6c9'); each(40, (k) => disc(g, rnd(k) * W, rnd(k + 1) * 380, 2 + 2 * hit(beat + k / 9), '#ffffffcc'));
    waves(g, 0, H - 100, '#0b4f3a', 24, 0);
    each(9, (k) => {
      const x = 70 + k * 145; const s = 0.6 + rnd(k) * 0.8; const y = H - 60 - (k % 2) * 30 - Math.abs(Math.sin((beat + k * 0.5) * Math.PI)) * 8;
      rect(g, x - 24 * s, y - 60 * s, 48 * s, 66 * s, '#f5ead6'); rect(g, x - 9 * s, y - 26 * s, 18 * s, 30 * s, '#6b4226');
      g.fillStyle = k % 3 ? p[2] : '#ffffff'; g.beginPath(); g.arc(x, y - 56 * s, 70 * s, Math.PI, TAU); g.fill();
      each(3, (j) => disc(g, x - 36 * s + j * 36 * s, y - (78 + (j === 1 ? 26 : 0)) * s, 10 * s, k % 3 ? '#fff' : p[2]));
    });
  },
  // Everybody in a queue, nine months of it, shuffling on the beat.
  queue(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    for (let x = -H; x < W; x += 120) poly(g, [[x, 0], [x + 60, 0], [x + 60 + H, H], [x + H, H]], p[1]);
    rect(g, 0, 60, W, 12, p[2]); rect(g, 0, H - 40, W, 40, '#111');
    const shuffle = Math.floor(beat) + clamp(mod(beat, 1) * 3);
    each(14, (k) => person(g, mod(k * 110 + shuffle * 22, 1540) - 100, H - 40, k === 6 ? p[2] : '#111', mod(Math.floor(beat), 2) ? 6 : -6));
    rect(g, W - 190, 90, 150, 70, '#111'); label(g, `N° ${String(9 + mod(Math.floor(t / 8), 90)).padStart(2, '0')}`, W - 115, 128, 38, 'pressstart2p', '#ff3b30');
  },
  // A protest: placards going up on every beat.
  protest(g, { beat, p }) {
    sky(g, p[0], p[1]);
    each(9, (k) => {
      const x = 70 + k * 145; const up = Math.abs(Math.sin((beat / 2 + k * 0.37) * Math.PI)) * 40; const y = H - 110 - up - rnd(k) * 40;
      rect(g, x - 4, y, 8, H - y, '#5b3a1e'); rect(g, x - 58, y - 62, 116, 70, k % 2 ? '#fff' : p[2]); label(g, ['NO!', '???', 'BOH', 'MAH', '!!!'][k % 5], x, y - 26, 36, 'permanentmarker', '#111');
    });
    waves(g, 0, H - 50, p[4], 14, 0);
  },
  // Sound rings spreading from both sides: a low hum made visible.
  hum(g, { beat, p }) {
    sky(g, p[0], p[1]); rings(g, -40, H / 2, beat, `${p[2]}88`); rings(g, W + 40, H / 2, beat + 0.5, `${p[2]}88`);
    g.strokeStyle = p[2]; g.lineWidth = 6; g.beginPath();
    for (let x = 0; x <= W; x += 10) { const y = H - 90 + Math.sin(x / 14 + beat * TAU) * 34 * (0.3 + hit(beat, 3)); if (x) g.lineTo(x, y); else g.moveTo(x, y); }
    g.stroke();
  },
  // An old documentary title: paper, a ruled frame and a projector's flicker.
  archive(g, { t, beat, p }) {
    rect(g, 0, 0, W, H, p[0]); rect(g, 40, 40, W - 80, H - 80, p[1]); rect(g, 56, 56, W - 112, H - 112, p[0]);
    each(50, (k) => disc(g, rnd(k + Math.floor(t * 12)) * W, rnd(k + 5 + Math.floor(t * 12)) * H, rnd(k) * 2.5, '#00000055'));
    rect(g, rnd(Math.floor(t * 8)) * W, 0, 2, H, '#00000044');
    at(g, 140, 140, () => { for (let k = 0; k < 5; k++) { g.rotate(TAU / 5); disc(g, 0, -34, 16, p[1]); } }, { rot: beat });
    at(g, W - 140, H - 140, () => { for (let k = 0; k < 5; k++) { g.rotate(TAU / 5); disc(g, 0, -34, 16, p[1]); } }, { rot: -beat });
  },
  // Under the sea, with tins of fish swimming past.
  sea(g, { t, beat, p }) {
    sky(g, p[0], p[1]);
    each(6, (k) => poly(g, [[k * 240, 0], [k * 240 + 70, 0], [k * 240 - 140 + Math.sin(t / 2 + k) * 50, H], [k * 240 - 300, H]], '#ffffff10'));
    each(9, (k) => { const dir = k % 2 ? 1 : -1; const x = mod(rnd(k) * W + dir * t * (60 + k * 9), W + 300) - 150; const y = k < 5 ? 50 + k * 30 : H - 190 + (k - 5) * 38;
      at(g, x, y, () => { g.save(); g.scale(dir * 2, 1); disc(g, 0, 0, 24, p[2]); g.restore(); poly(g, [[-dir * 40, 0], [-dir * 74, -24], [-dir * 74, 24]], p[2]); disc(g, dir * 26, -6, 5, '#111'); }); });
    each(24, (k) => disc(g, rnd(k + 40) * W, H - mod(t * (40 + k * 3) + rnd(k) * H, H), 3 + rnd(k) * 7, '#ffffff55'));
  },
  // A jazz sleeve: big flat shapes that move a step each bar, over a brushed rhythm.
  jazz(g, { beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    const step = Math.floor(beat / 4) + back(mod(beat / 4, 1) * 3);
    disc(g, 150 + mod(step * 90, 200), 170, 130, p[1]); rect(g, 1000 - mod(step * 60, 160), 430, 300, 300, p[2]);
    at(g, 1080, 150, () => poly(g, [[0, -120], [110, 80], [-110, 80]], p[4]), { rot: (step * TAU) / 12 });
    each(5, (k) => { g.strokeStyle = '#11111166'; g.lineWidth = 3; g.beginPath(); g.moveTo(0, H - 130 + k * 20); g.bezierCurveTo(W / 3, H - 200 + k * 20 + Math.sin(step + k) * 60, (W * 2) / 3, H - 60 + k * 20, W, H - 130 + k * 20); g.stroke(); });
    each(16, (k) => rect(g, 60 + k * 74, H - 40 - 40 * hit(beat + k / 4, 3) * rnd(k), 30, 60, '#111'));
  },
  // Too many spotlights and mirrors: a karaoke bar devoted to one man.
  karaoke(g, { beat, p }) {
    sky(g, p[0], p[1]);
    for (const [x, k] of [[120, 0], [440, 1], [840, 2], [1160, 3]]) poly(g, [[x - 20, 0], [x + 20, 0], [x + 170 + Math.sin(beat / 2 + k) * 190, H], [x - 170 + Math.sin(beat / 2 + k) * 190, H]], k % 2 ? `${p[2]}30` : '#ffffff1e');
    each(24, (k) => { const on = mod(Math.floor(beat) + k, 3) === 0; const x = 30 + k * 53; disc(g, x, 28, 11, on ? '#fff3b0' : '#6b5a20'); disc(g, x, H - 28, 11, on ? '#fff3b0' : '#6b5a20'); });
    each(8, (k) => label(g, 'IO', 90 + (k % 2) * 1100 + (k % 4 > 1 ? 30 : -30), 130 + Math.floor(k / 2) * 150, 44 + 26 * hit(beat + k / 8), 'anton', `${p[2]}66`));
  },
  // A beach in the heat: ice lollies, parasol, sea.
  beach(g, { t, beat, p }) {
    sky(g, p[0], p[1]); disc(g, 1090, 130, 80 + 8 * hit(beat), '#fff3b0'); waves(g, t, H - 190, '#1e96b8', 14); waves(g, t, H - 120, '#f4d6a0', 10, 0.2);
    [[150, '#ff5d8f'], [330, '#ff9f1c'], [930, '#8ac926'], [1120, '#b5179e']].forEach(([x, f], k) => at(g, x, H - 120 - Math.abs(Math.sin((beat / 2 + k / 4) * Math.PI)) * 18, () => {
      rect(g, -8, 0, 16, 70, '#c89b6d'); rect(g, -38, -130, 76, 132, f); disc(g, 0, -130, 38, f); rect(g, -22, -128, 10, 110, '#ffffff66');
    }, { rot: Math.sin(beat / 2 + k) * 0.15 }));
  },
  // Sixties surf: a striped sun and rows of waves carrying boards.
  surf(g, { t, beat, p }) {
    sky(g, p[0], p[1]); disc(g, W / 2, 380, 250, p[2]); each(7, (k) => rect(g, 360, 400 + k * 30, 560, 6 + k * 2, p[1]));
    waves(g, t, H - 200, '#127a8a', 30, 2); waves(g, -t, H - 130, '#0b5566', 34, 2.4);
    each(3, (k) => at(g, mod(t * 130 + k * 500, W + 300) - 150, H - 175 + Math.sin(beat * Math.PI + k) * 22, () => { g.save(); g.scale(4, 1); disc(g, 0, 0, 18, ['#ff4d6d', '#ffd23f', '#f8f9fa'][k]); g.restore(); person(g, 0, -10, '#111', 8); }, { rot: Math.sin(beat + k) * 0.12 }));
    waves(g, t, H - 60, '#063845', 20, 3);
  },
  // Blast-off: stars rushing, a rocket climbing.
  launch(g, { t, beat, p }) {
    sky(g, p[0], p[1]); each(90, (k) => rect(g, rnd(k) * W, mod(rnd(k + 1) * H + t * (80 + rnd(k) * 300), H), 2, 6 + rnd(k) * 16, '#ffffff99'));
    at(g, 150, H - 60 - mod(t * 34, H + 300), () => { poly(g, [[-40, 0], [40, 0], [40, -130], [0, -200], [-40, -130]], '#e9ecef'); disc(g, 0, -110, 18, p[2]); poly(g, [[-40, -40], [-75, 20], [-40, 0]], p[2]); poly(g, [[40, -40], [75, 20], [40, 0]], p[2]);
      each(3, (k) => poly(g, [[-30 + k * 20, 0], [-10 + k * 20, 0], [-20 + k * 20, 50 + 50 * hit(beat + k / 3, 3)]], '#ff9f1c')); });
    disc(g, W - 120, H + 60, 240, p[4]);
  },
  // A hard night in a small town: brick, bars of light, a siren going round.
  street(g, { beat, p }) {
    sky(g, p[0], p[1]); skyline(g, 40, H - 40, p[4], p[2], beat);
    each(13, (k) => rect(g, 40 + k * 100, 0, 10, H, '#00000055'));
    rect(g, 0, 0, W / 2, H, `rgba(220,30,40,${0.16 * hit(beat / 2, 3)})`); rect(g, W / 2, 0, W / 2, H, `rgba(40,80,230,${0.16 * hit(beat / 2 + 0.5, 3)})`);
  },
  // A stadium: banks of floodlights and a sea of raised arms.
  stadium(g, { beat, p }) {
    sky(g, p[0], p[1]);
    for (const x of [150, W - 150]) { each(12, (k) => disc(g, x - 66 + (k % 4) * 44, 50 + Math.floor(k / 4) * 40, 16, mod(Math.floor(beat) + k, 4) ? '#fff8d6' : p[2])); poly(g, [[x - 80, 120], [x + 80, 120], [W / 2 + (x < W / 2 ? 140 : -140), H]], '#fff3c418'); }
    each(44, (k) => { const x = k * 30; const y = H - 40 - Math.abs(Math.sin((beat + rnd(k) * 0.3) * Math.PI)) * 26 - rnd(k) * 60; rect(g, x, y, 10, H - y, p[4]); disc(g, x + 5, y, 11, p[4]); });
  },
  // Seventies neon: a mirror ball, a chequered floor that lights up, a big moustache.
  disco(g, { beat, p }) {
    sky(g, p[0], p[1]);
    each(40, (k) => disc(g, mod(rnd(k) * W + beat * 60, W), rnd(k + 2) * H * 0.7, 4 + rnd(k) * 10, `${p[2]}55`));
    for (let x = 0; x < 16; x++) for (let y = 0; y < 2; y++) rect(g, x * 80, H - 130 + y * 65, 76, 61, rnd(x * 7 + y * 13 + Math.floor(beat)) > 0.55 ? p[2] : p[4]);
    rect(g, W / 2 - 2, 0, 4, 40, '#ccc'); disc(g, W / 2, 85, 55, '#cfd8dc'); each(16, (k) => rect(g, W / 2 - 40 + (k % 4) * 22, 48 + Math.floor(k / 4) * 20, 14, 12, mod(k + Math.floor(beat * 2), 3) ? '#90a4ae' : '#fff'));
    for (const s of [-1, 1]) { disc(g, 110 + s * 42, 130, 34, '#1b1012'); disc(g, 110 + s * 84, 114, 18, '#1b1012'); }
  },
  // Funk: an equaliser as wide as the screen.
  funk(g, { beat, p }) {
    rect(g, 0, 0, W, H, p[0]);
    each(32, (k) => { const h = 40 + 220 * rnd(k + Math.floor(beat * 2) * 37) * (0.35 + hit(beat * 2, 3)); each(Math.ceil(h / 22), (j) => rect(g, k * 40 + 4, H - 22 - j * 22, 32, 16, j > 7 ? p[2] : p[1])); });
    each(3, (k) => { g.strokeStyle = p[4]; g.lineWidth = 10; g.beginPath(); for (let x = 0; x <= W; x += 20) { const y = 70 + k * 30 + Math.sin(x / 70 + beat * Math.PI + k) * 28; if (x) g.lineTo(x, y); else g.moveTo(x, y); } g.stroke(); });
  },
};
