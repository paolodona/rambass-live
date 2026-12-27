// How loud a song is (ITU-R BS.1770, the LUFS number), and how much to turn each one so that they
// sit at the same level. Pure sums on Float32Arrays.

const filters = (rate) => {
  // The two filters of the standard, worked out for any rate (as libebur128 does).
  const biquad = (f0, q, make) => { const k = Math.tan((Math.PI * f0) / rate); return make(k, q, 1 + k / q + k * k); };
  const shelf = biquad(1681.974450955533, 0.7071752369554196, (k, q, a0) => {
    const vh = 10 ** (3.999843853973347 / 20); const vb = vh ** 0.4996667741545416;
    return [(vh + (vb * k) / q + k * k) / a0, (2 * (k * k - vh)) / a0, (vh - (vb * k) / q + k * k) / a0, (2 * (k * k - 1)) / a0, (1 - k / q + k * k) / a0];
  });
  const high = biquad(38.13547087602444, 0.5003270373238773, (k, q, a0) => [1, -2, 1, (2 * (k * k - 1)) / a0, (1 - k / q + k * k) / a0]);
  return [shelf, high];
};

/** `{lufs, peak}` of channels at `rate`. Silence is -Infinity. */
export function measure(channels, rate) {
  const step = Math.round(rate / 10); const count = Math.floor(channels[0].length / step);
  const power = new Float64Array(count); let peak = 0;
  for (const samples of channels) {
    const state = filters(rate).map((c) => [c, 0, 0]);
    for (let n = 0; n < count * step; n += 1) {
      let x = samples[n]; const a = Math.abs(x); if (a > peak) peak = a;
      for (const s of state) {
        const [b0, b1, b2, a1, a2] = s[0]; const y = b0 * x + s[1];
        s[1] = b1 * x - a1 * y + s[2]; s[2] = b2 * x - a2 * y; x = y;
      }
      power[(n / step) | 0] += x * x;
    }
  }
  const lufs = (p) => -0.691 + 10 * Math.log10(p);
  const blocks = [];
  for (let i = 0; i + 4 <= count; i += 1) blocks.push((power[i] + power[i + 1] + power[i + 2] + power[i + 3]) / (4 * step));
  const mean = (list) => list.reduce((a, b) => a + b, 0) / list.length;
  const loud = blocks.filter((p) => lufs(p) > -70);
  if (!loud.length) return { lufs: -Infinity, peak };
  const gate = lufs(mean(loud)) - 10;
  return { lufs: lufs(mean(loud.filter((p) => lufs(p) > gate))), peak };
}

export const TARGET = -14;      // as loud as records are streamed at; the desk does the rest
export const CEILING = -1;      // dB below full scale that no peak may pass

/** dB to turn each song by, so they are equally loud and none clips: `[{lufs, peak} | null]`. One
 *  song with sharp peaks brings all of them down together, by 6 dB at the most. */
export function gains(measured) {
  const real = measured.filter((m) => m && Number.isFinite(m.lufs) && m.peak > 0);
  const room = (m) => CEILING - 20 * Math.log10(m.peak);
  const target = Math.max(TARGET - 6, Math.min(TARGET, ...real.map((m) => m.lufs + room(m))));
  return measured.map((m) => (m && Number.isFinite(m.lufs) && m.peak > 0 ? Math.min(target - m.lufs, room(m)) : 0));
}
