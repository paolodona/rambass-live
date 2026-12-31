// The grid's drum kit: recordings where `load()` found them, and under them a kit made of sums: every drum of `rambass.drummap.CANONICAL` as a short piece of sound,
// so a change on the grid is heard at once, before anything is rendered. The sums need no
// download. It is for judging what is played and when, not for the gig.
//
//   const kit = new Kit(ctx, destination);  kit.play('snare', when, 100);  kit.silence();
//
// `renderVoice(name, sampleRate)` needs no browser: it is a plain Float32Array, the same each time.

/** Name on screen, top row to bottom, as a drummer's part is written. */
export const DRUMS = [
  ['crash', 'Crash'], ['crash_2', 'Crash 2'], ['crash_choke', 'Crash, choked'],
  ['china', 'China'], ['china_choke', 'China, choked'], ['splash', 'Splash'],
  ['ride', 'Ride'], ['ride_2', 'Ride 2'], ['ride_bell', 'Ride bell'],
  ['hihat_open', 'Hi-hat, open'], ['hihat_closed', 'Hi-hat, closed'], ['hihat_pedal', 'Hi-hat, foot'],
  ['tom_highest', 'Tom, highest'], ['tom_high', 'Tom, high'], ['tom_high_mid', 'Tom, high mid'],
  ['tom_mid', 'Tom, mid'], ['tom_low_mid', 'Tom, low mid'], ['tom_low', 'Floor tom'],
  ['snare', 'Snare'], ['snare_electric', 'Snare, electric'], ['sidestick', 'Side-stick'], ['clap', 'Clap'],
  ['kick', 'Kick'], ['kick_alt', 'Kick 2'], ['tambourine', 'Tambourine'], ['cowbell', 'Cowbell'],
];
const NAMES = new Map(DRUMS);
const ORDER = new Map(DRUMS.map(([name], i) => [name, i]));
export const drumName = (name) => NAMES.get(name) || (/^note\d+$/.test(name) ? `Unknown, note ${name.slice(4)}` : name);
export const inOrder = (names) => [...names].sort((a, b) => (ORDER.get(a) ?? 99) - (ORDER.get(b) ?? 99) || a.localeCompare(b));

// ── building blocks ────────────────────────────────────────────────────
const TAU = Math.PI * 2;
/** Noise that is the same every time (mulberry32), or one drum would sound new at each visit. */
function noise(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 2147483648 - 1;
  };
}
const fall = (t, seconds) => Math.exp(-6.9 * t / seconds);   // down 60 dB after `seconds`

/** A filter with two poles (RBJ): 'low', 'high' or 'band'. */
function filter(kind, rate, hz, q = 0.707) {
  const w = TAU * Math.min(hz, rate * 0.45) / rate; const cos = Math.cos(w); const al = Math.sin(w) / (2 * q);
  const [b0, b1, b2] = kind === 'low' ? [(1 - cos) / 2, 1 - cos, (1 - cos) / 2]
    : kind === 'high' ? [(1 + cos) / 2, -1 - cos, (1 + cos) / 2] : [al, 0, -al];
  const a0 = 1 + al; let x1 = 0; let x2 = 0; let y1 = 0; let y2 = 0;
  return (x) => {
    const y = (b0 * x + b1 * x1 + b2 * x2 + 2 * cos * y1 - (1 - al) * y2) / a0;
    x2 = x1; x1 = x; y2 = y1; y1 = y;
    return y;
  };
}

/** A skin: a tone that drops, and the stick on it. */
const skin = ({ from, to, drop = 0.05, ring, click = 0.3, seed, tone = 1 }) => ({ seconds: ring * 1.05, make(rate) {
  const n = noise(seed); const tick = filter('band', rate, 3200, 0.8); let phase = 0; let over = 0;
  return (t) => {
    const hz = to + (from - to) * Math.exp(-t / drop);
    phase += TAU * hz / rate; over += TAU * hz * 1.59 / rate;
    return (Math.sin(phase) + 0.22 * Math.sin(over) * fall(t, ring * 0.4)) * fall(t, ring) * tone
      + tick(n()) * click * fall(t, 0.03) * 4;
  };
} });

/** Wires and shell. */
const snare = ({ hz, body, wires, ring, low = 1400, seed }) => ({ seconds: ring * 1.1, make(rate) {
  const n = noise(seed); const hi = filter('high', rate, low); const top = filter('low', rate, 9500); let a = 0; let b = 0;
  return (t) => {
    a += TAU * (hz + 70 * Math.exp(-t / 0.012)) / rate; b += TAU * hz * 1.72 / rate;
    return (Math.sin(a) + 0.6 * Math.sin(b)) * body * fall(t, 0.16) + top(hi(n())) * wires * fall(t, ring);
  };
} });

/** Metal: tones that have nothing to do with each other, and hiss. */
const metal = ({ ring, high, bell = 0, base = 320, tones = 0.5, hiss = 0.6, swell = 0, stick = 0.25, seed }) => ({ seconds: ring * 0.9, make(rate) {
  const n = noise(seed); const hi = filter('high', rate, high); const top = filter('high', rate, high * 0.8);
  const parts = [2, 3.01, 4.16, 5.43, 6.79, 8.21].map((k) => k * base); const at = parts.map(() => 0);
  return (t) => {
    let sum = 0;
    for (let i = 0; i < parts.length; i += 1) { at[i] += parts[i] / rate; sum += at[i] % 1 < 0.5 ? 1 : -1; }
    const up = swell ? 1 - Math.exp(-t / swell) : 1;
    const chime = bell ? (Math.sin(TAU * base * 2.6 * t) + 0.7 * Math.sin(TAU * base * 3.93 * t)) * bell * fall(t, ring * 0.7) : 0;
    return (top(sum / 6) * tones + hi(n()) * hiss * up) * (0.65 * fall(t, ring) + 0.35 * fall(t, ring * 0.25)) + chime + hi(n()) * stick * fall(t, 0.02);
  };
} });

const block = ({ tones, ring, click = 0.5, seed }) => ({ seconds: ring * 1.2, make(rate) {
  const n = noise(seed); const tick = filter('band', rate, 2600, 1.2);
  return (t) => tones.reduce((s, [hz, loud]) => s + Math.sin(TAU * hz * t) * loud, 0) * fall(t, ring) + tick(n()) * click * 3 * fall(t, 0.018);
} });

const clap = { seconds: 0.35, make(rate) {
  const n = noise(41); const band = filter('band', rate, 1300, 1.1);
  return (t) => band(n()) * 3 * ([0, 0.011, 0.023].reduce((s, at) => s + (t >= at && t < at + 0.012 ? fall(t - at, 0.02) : 0), 0) + (t > 0.03 ? 0.8 * fall(t - 0.03, 0.24) : 0));
} };
const jingles = { seconds: 0.3, make(rate) {
  const n = noise(43); const hi = filter('high', rate, 7200);
  return (t) => hi(n()) * (fall(t, 0.09) + 0.7 * fall(Math.max(0, t - 0.035), 0.22) * (t > 0.035 ? 1 : 0));
} };

const tom = (hz, seed) => skin({ from: hz * 1.55, to: hz, drop: 0.045, ring: 0.5 + 24 / hz, click: 0.16, seed });
const VOICES = {
  kick: [skin({ from: 165, to: 52, drop: 0.022, ring: 0.36, click: 0.42, seed: 1 }), 1],
  kick_alt: [skin({ from: 150, to: 47, drop: 0.026, ring: 0.4, click: 0.34, seed: 2 }), 1],
  snare: [snare({ hz: 186, body: 0.62, wires: 0.8, ring: 0.26, seed: 3 }), 0.85],
  snare_electric: [snare({ hz: 232, body: 0.45, wires: 0.9, ring: 0.17, low: 2400, seed: 4 }), 0.8],
  sidestick: [block({ tones: [[1720, 0.6], [2410, 0.3], [820, 0.4]], ring: 0.055, click: 0.6, seed: 5 }), 0.6],
  clap: [clap, 0.7],
  hihat_closed: [metal({ ring: 0.075, high: 7600, tones: 0.35, seed: 6 }), 0.42],
  hihat_pedal: [metal({ ring: 0.055, high: 5200, tones: 0.3, hiss: 0.5, stick: 0, seed: 7 }), 0.36],
  hihat_open: [metal({ ring: 0.75, high: 6600, tones: 0.45, seed: 8 }), 0.45],
  tom_low: [tom(78, 9), 0.9], tom_low_mid: [tom(97, 10), 0.88], tom_mid: [tom(118, 11), 0.86],
  tom_high_mid: [tom(142, 12), 0.84], tom_high: [tom(170, 13), 0.82], tom_highest: [tom(205, 14), 0.8],
  crash: [metal({ ring: 2.1, high: 3600, base: 285, swell: 0.006, hiss: 0.8, seed: 15 }), 0.62],
  crash_2: [metal({ ring: 1.8, high: 4500, base: 344, swell: 0.006, hiss: 0.8, seed: 16 }), 0.6],
  crash_choke: [metal({ ring: 0.32, high: 3600, base: 285, hiss: 0.8, seed: 17 }), 0.62],
  ride: [metal({ ring: 1.1, high: 6200, base: 410, tones: 0.3, hiss: 0.28, bell: 0.1, stick: 0.8, seed: 18 }), 0.46],
  ride_2: [metal({ ring: 0.9, high: 5400, base: 366, tones: 0.34, hiss: 0.3, bell: 0.08, stick: 0.8, seed: 19 }), 0.46],
  ride_bell: [metal({ ring: 1.2, high: 6000, base: 415, tones: 0.14, hiss: 0.1, bell: 0.55, stick: 0.5, seed: 20 }), 0.5],
  china: [metal({ ring: 1.2, high: 2300, base: 233, tones: 0.8, hiss: 0.9, swell: 0.012, seed: 21 }), 0.6],
  china_choke: [metal({ ring: 0.28, high: 2300, base: 233, tones: 0.8, hiss: 0.9, seed: 22 }), 0.6],
  splash: [metal({ ring: 0.5, high: 5600, base: 455, hiss: 0.8, seed: 23 }), 0.55],
  tambourine: [jingles, 0.5],
  cowbell: [block({ tones: [[562, 0.5], [845, 0.5], [1690, 0.12]], ring: 0.3, click: 0.2, seed: 24 }), 0.5],
  // Not drums: the click to play against, and what an unknown note sounds like.
  click: [block({ tones: [[1600, 0.6]], ring: 0.03, click: 0.2, seed: 25 }), 0.5],
  click_one: [block({ tones: [[2400, 0.6]], ring: 0.04, click: 0.2, seed: 26 }), 0.6],
};
export const canPlay = (name) => Object.hasOwn(VOICES, name);

export function renderVoice(name, rate = 44100) {
  const [voice, loud] = VOICES[canPlay(name) ? name : 'click'];
  const out = new Float32Array(Math.ceil(voice.seconds * rate));
  const at = voice.make(rate); let top = 0;
  for (let i = 0; i < out.length; i += 1) { out[i] = at(i / rate); top = Math.max(top, Math.abs(out[i])); }
  const fade = Math.min(out.length, Math.round(rate * 0.012)); const scale = loud / (top || 1);
  for (let i = 0; i < out.length; i += 1) out[i] *= scale * Math.min(1, (out.length - i) / fade);
  return out;
}

/** How loud a MIDI velocity is: 127 is full, 64 about 11 dB under it. */
export const gainOf = (velocity) => (Math.min(127, Math.max(1, velocity)) / 127) ** 1.8;

/** Which ringing drums a new one stops, as a foot or a hand would. */
export const chokes = (name) => ({
  hihat_closed: ['hihat_open'], hihat_pedal: ['hihat_open'], hihat_open: ['hihat_open'],
  crash_choke: ['crash', 'crash_2'], china_choke: ['china'],
}[name] || []);

/** The recorded kit has fewer toms than a part can name, so these play one recording faster. */
const FASTER = { tom_highest: 1.26, tom_high: 1.12 };

/** The studio kit keeps the plug-in's balance, which is a mix for a record and not for checking a
 *  part: its ride bell is 30 dB under its kick. What the hardest hit of each drum is brought up to
 *  here, in dB of its loudest 50 ms. Nothing is turned down, so kick, snare and toms stay. */
const AT_LEAST = {
  crash: -14, crash_2: -14, crash_choke: -14, china: -14, china_choke: -14,
  ride: -19, ride_2: -19, ride_bell: -16, splash: -16,
  hihat_open: -17, hihat_closed: -19, hihat_pedal: -24,
  sidestick: -18, cowbell: -18, tambourine: -20, kick: -15, kick_alt: -15,
};
/** A slot that is all but silent is left nearly so, not turned into noise. */
const MOST = 24;

function loudest(buffer, rate) {
  const data = buffer.getChannelData?.(0);
  if (!data) return 0;
  const n = Math.round((buffer.sampleRate || rate) * 0.05);
  let sum = 0; let top = 0;
  for (let i = 0; i < data.length; i += 1) {
    sum += data[i] * data[i];
    if (i >= n) sum -= data[i - n] * data[i - n];
    top = Math.max(top, sum);
  }
  return Math.sqrt(top / n);
}

/** One factor for a drum, so its soft recordings keep their distance under its hard ones. */
function makeup(name, layers, rate) {
  const top = Math.max(...layers.map((l) => loudest(l.buffer, rate)));
  if (!top) return 1;
  const up = (AT_LEAST[name] ?? -16) - 20 * Math.log10(top);
  return 10 ** (Math.min(MOST, Math.max(0, up)) / 20);
}

/** Where a recorded kit may be, best first. */
const KITS = ['../../api/v1/kit/', '../kit/'].map((path) => new URL(path, import.meta.url).href);

export class Kit {
  constructor(ctx, out) {
    this.recorded = false; this.levels = {}; this.ctx = ctx; this.out = out; this.buffers = new Map(); this.samples = new Map(); this.makeup = new Map(); this.ringing = new Set(); }

  /** Fetch a recorded kit and say who made it: the studio one the site holds
   *  (recorded on the PC with the plug-in), or else the downloaded one (`docker/build_kit.py`). A drum that is
   *  not in it, or all of them when neither can be had, stays one of the sums above. */
  async load(bases = KITS) {
    for (const base of bases) {
      const credit = await this.#from(base);
      if (credit !== null) return credit;
    }
    return '';
  }

  async #from(base) {
    try {
      const get = async (file) => { const res = await fetch(base + file); if (!res.ok) throw new Error(file); return res; };
      const { drums, credit, recorded } = await (await get('kit.json')).json();
      const sounds = new Map();      // several drums may share a file
      const sound = (file) => { if (!sounds.has(file)) sounds.set(file, get(file).then(async (res) => this.ctx.decodeAudioData(await res.arrayBuffer()))); return sounds.get(file); };
      const got = await Promise.all(Object.entries(drums).map(async ([name, layers]) => [name,
        await Promise.all(layers.map(async ({ file, upto, at }) => ({ upto, at, buffer: await sound(file) })))]));
      for (const [name, layers] of got) {
        this.samples.set(name, layers);
        // The downloaded kit is levelled already.
        if (recorded) this.makeup.set(name, makeup(name, layers, this.ctx.sampleRate));
      }
      this.recorded = Boolean(recorded);
      return credit;
    } catch { return null; }
  }

  #layer(name, velocity) {
    const layers = this.samples.get(name);
    return layers && (layers.find((l) => velocity <= l.upto) || layers[layers.length - 1]);
  }

  buffer(name, velocity = 100) {
    const layer = this.#layer(name, velocity);
    if (layer) return layer.buffer;
    if (!this.buffers.has(name)) {
      const samples = renderVoice(name, this.ctx.sampleRate);
      const buffer = this.ctx.createBuffer(1, samples.length, this.ctx.sampleRate);
      buffer.getChannelData(0).set(samples);
      this.buffers.set(name, buffer);
    }
    return this.buffers.get(name);
  }

  /** `when` on the context's clock; in the past means now. */
  play(name, when = 0, velocity = 100, out = this.out) {
    const at = Math.max(when, this.ctx.currentTime);
    for (const v of this.ringing) if (chokes(name).includes(v.name) && v.at < at) this.#stop(v, at);
    const source = this.ctx.createBufferSource(); const gain = this.ctx.createGain();
    source.buffer = this.buffer(name, velocity);
    // The studio kit's samples are as loud as the kit plays them `at` one strength, so they are
    // turned from there (and the quiet drums brought up); the others are all levelled, and turned
    // down from full.
    const recordedAt = this.#layer(name, velocity)?.at;
    if (this.samples.has(name) && !this.recorded && FASTER[name]) source.playbackRate.value = FASTER[name];
    gain.gain.value = gainOf(velocity) / (recordedAt ? gainOf(recordedAt) : 1) * (this.makeup.get(name) ?? 1) * (this.levels[name] ?? 1);
    source.connect(gain); gain.connect(out);
    const voice = { name, at, source, gain };
    this.ringing.add(voice);
    source.onended = () => { this.ringing.delete(voice); gain.disconnect(); };
    source.start(at);
    return voice;
  }

  #stop(voice, at) {
    voice.gain.gain.setTargetAtTime(0, at, 0.012);
    try { voice.source.stop(at + 0.08); } catch { /* it had ended */ }
  }

  /** Stop what rings and what was planned. */
  silence() { for (const v of this.ringing) this.#stop(v, this.ctx.currentTime); }
}
