// Four recordings and a kit, all of them running, and switches that only mute. A sound that was
// stopped and started again comes back late, and in a tool for judging hits that is a wrong hit.
//
// The new part keeps to the click, the original breathes. Each has its own band: the one lined up
// with the click, and the one from the recording. `audible` is the only place that pairs them.
import { Kit } from '../lib/kit.js';
import { rawFetch, songPath, ApiError } from '../api.js';

export const BAND_LEVEL = 0.5;
export const SIDES = ['ref', 'ref-band', 'cand', 'cand-band'];
/** What is heard: `side` 'original' or 'new', with the band or without, on which kit. */
export function audible({ side, band = false, studio = false, click = false }) {
  const original = side === 'original';
  return { ref: original ? 1 : 0, 'ref-band': original && band ? BAND_LEVEL : 0,
    kit: !original && !studio ? 1 : 0, cand: !original && studio ? 1 : 0,
    'cand-band': !original && band ? BAND_LEVEL : 0, click: !original && click ? 0.6 : 0 };
}
/** How long one time round is: as long as the section lasts on the side that is heard. */
export const roundLength = (s, side) => (side === 'original' && s.original ? s.original.duration : s.duration);
const AHEAD = 0.18; const EVERY = 40;

export class DrumPlayer {
  /** `hits(section)` -> [{at, drum, loud}] and `clicks(section)` -> [{at, one}] are asked over and
   *  over while it plays, so a change is heard the next time it comes round. */
  constructor(ref, { hits, clicks, barOne, onState = () => {}, onError = () => {}, onKit = () => {}, Context } = {}) {
    Object.assign(this, { ref, hits, clicks, barOne, onState, onError, onKit });
    this.Context = Context || globalThis.AudioContext || globalThis.webkitAudioContext;
    this.how = { side: 'new', band: true, studio: false, click: false };
    this.clips = new Map(); this.playing = false; this.section = null; this.round = null; this.loading = 0;
  }
  #open() {
    if (this.ctx) return;
    this.ctx = new this.Context({ latencyHint: 'interactive' });
    // On an iPhone the ring switch would silence it otherwise.
    try { if (navigator.audioSession) navigator.audioSession.type = 'playback'; } catch { /* fine */ }
    this.gains = {};
    const all = this.ctx.createDynamicsCompressor();   // so a crash on a kick does not crackle
    all.threshold.value = -6; all.ratio.value = 8; all.attack.value = 0.002; all.release.value = 0.12;
    all.connect(this.ctx.destination);
    for (const [name, level] of Object.entries(audible(this.how))) {
      const g = this.ctx.createGain(); g.gain.value = level; g.connect(all); this.gains[name] = g;
    }
    this.kit = new Kit(this.ctx, this.gains.kit);
    this.kit.load().then((credit) => this.onKit(credit));
    this.direct = this.ctx.createGain(); this.direct.connect(all);
  }
  /** A switch: louder or silent, and nothing starts or stops. */
  set(how) {
    this.how = { ...this.how, ...how };
    if (!this.ctx) return;
    for (const [name, level] of Object.entries(audible(this.how))) this.gains[name].gain.setTargetAtTime(level, this.ctx.currentTime, 0.008);
  }
  url(s, side) { return `${songPath(this.ref)}/drums/clip?side=${side}&bar=${s.bar}&beat=${s.beat}&v=${s.clips[side]}${this.barOne === undefined ? '' : `&bar1=${this.barOne}`}`; }
  async #clip(s, side) {
    const v = s.clips && s.clips[side];
    if (!v) return null;
    if (!this.clips.has(v)) {
      const get = (async () => {
        const res = await rawFetch(this.url(s, side));
        if (!res.ok) { let body = null; try { body = await res.json(); } catch { /* not ours */ } throw new ApiError(res.status, body); }
        return this.ctx.decodeAudioData(await res.arrayBuffer());
      })();
      this.clips.set(v, get);
      get.catch(() => this.clips.delete(v));
      while (this.clips.size > 12) this.clips.delete(this.clips.keys().next().value);
    }
    return this.clips.get(v);
  }
  /** Get the recordings of a section. One that cannot be had is said, and the rest plays. */
  async load(s) {
    this.#open();
    const turn = this.loading += 1;
    const sides = SIDES.filter((side) => s.clips && s.clips[side] && (side !== 'cand' || this.how.studio));
    const got = {}; let failed = null;
    await Promise.all(sides.map(async (side) => {
      try { got[side] = await this.#clip(s, side); } catch (err) { failed = err; }
    }));
    if (turn !== this.loading) return false;
    if (failed) this.onError(failed);
    this.sounds = got; this.section = s;
    return true;
  }
  original() { return this.sounds && this.sounds.ref; }

  /** `from` is where in the section to begin, 0 to 1. The next time round is the whole of it. */
  async play(s, from = 0) {
    this.#open();
    const wake = this.ctx.resume();   // inside the tap, or a phone stays silent
    this.stop();
    const turn = this.turn = (this.turn || 0) + 1;
    this.playing = true; this.onState();
    const ok = await this.load(s);
    await wake;
    if (!ok || turn !== this.turn || !this.playing) return;
    this.#round(this.ctx.currentTime + 0.08, from);
    this.timer = setInterval(() => this.#tick(), EVERY);
    this.#tick();
    this.onState();
  }
  #round(at, from = 0) {
    const s = this.section; const length = roundLength(s, this.how.side);
    const skip = Math.min(0.999, Math.max(0, from)) * length;
    const sources = Object.entries(this.sounds).map(([side, buffer]) => {
      const source = this.ctx.createBufferSource(); source.buffer = buffer; source.connect(this.gains[side]);
      source.start(at, skip); source.stop(at + length - skip);
      return source;
    });
    this.before = this.round;
    // `at` is when the section began, or would have: everything is counted from it.
    this.round = { at: at - skip, length, sources, done: new Set() };
  }
  #tick() {
    if (!this.playing || !this.round) return;
    const now = this.ctx.currentTime;
    this.#plan(this.round, now);
    if (now + AHEAD >= this.round.at + this.round.length) { this.#round(this.round.at + this.round.length); this.#plan(this.round, now); }
  }
  #plan(round, now) {
    // Always at the click's pace, whichever side is heard: its band keeps to that too.
    const due = (at) => { const t = round.at + at; return t >= now - 0.03 && t < now + AHEAD && t < round.at + round.length - 0.001 ? t : null; };
    for (const hit of this.hits(this.section)) {
      const id = `${hit.at.toFixed(4)}|${hit.drum}`; const t = due(hit.at);
      if (t !== null && !round.done.has(id)) { round.done.add(id); this.kit.play(hit.drum, t, hit.loud); }
    }
    for (const c of this.clicks(this.section)) {
      const id = `click|${c.at.toFixed(4)}`; const t = due(c.at);
      if (t !== null && !round.done.has(id)) { round.done.add(id); this.kit.play(c.one ? 'click_one' : 'click', t, 110, this.gains.click); }
    }
  }
  stop() {
    clearInterval(this.timer);
    for (const r of [this.before, this.round]) for (const source of (r ? r.sources : [])) { try { source.stop(); } catch { /* had ended */ } }
    if (this.kit) this.kit.silence();
    this.round = this.before = null;
    if (this.playing) { this.playing = false; this.onState(); }
  }
  /** Where it is, 0..1 through the section, or null. */
  where() {
    if (!this.playing || !this.round) return null;
    const now = this.ctx.currentTime - (this.ctx.outputLatency || 0);
    const r = now < this.round.at && this.before ? this.before : this.round;
    return Math.min(1, Math.max(0, (now - r.at) / roundLength(this.section, this.how.side)));
  }
  /** One hit now, for somebody who just made it. */
  tap(drum, loud) { this.#open(); this.ctx.resume(); this.kit.play(drum, 0, loud, this.direct); }
  close() { this.stop(); this.loading += 1; if (this.ctx) this.ctx.close().catch(() => {}); this.ctx = null; this.clips.clear(); }
}
