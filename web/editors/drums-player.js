// Four recordings and a kit, all of them running, and switches that only mute. A sound that was
// stopped and started again comes back late, and in a tool for judging hits that is a wrong hit.
//
// The new part keeps to the click. Once the site has lined the song up, the original does too: its
// drums and its band are stretched onto the click with one map, and the server cuts all four sides
// at the same place and length, so a switch lands on the same beat. Before that the original
// breathes, with the band from the recording under it. `audible` is the only place that pairs them.
import { Kit } from '../lib/kit.js';
import { rawFetch, songPath, ApiError } from '../api.js';
import { shiftFor, onPitch } from '../lib/pitch.js';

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
/** Is the original of this section on the click's clock (`original.clock` from the server)? */
export const onOneClock = (s) => !s.original || s.original.clock === 'grid';
const AHEAD = 0.18; const EVERY = 40;

export const SPEEDS = [100, 75, 50];

export class DrumPlayer {
  /** `hits(section)` -> [{at, drum, loud}] and `clicks(section)` -> [{at, one}] are asked over and
   *  over while it plays, so a change is heard the next time it comes round. */
  /** `shift` is the song's (the song page's `pitch.shift`): what brings the recording to the gig.
   *  Whether it is used is the song's pitch switch; which sides it moves is the server's. */
  constructor(ref, { hits, clicks, shift = 0, onState = () => {}, onError = () => {}, onKit = () => {}, Context } = {}) {
    Object.assign(this, { ref, hits, clicks, onState, onError, onKit });
    this.gig = Number(shift) || 0;
    // The other pitch is other clips: what plays starts again where it was, as for a speed.
    this.quiet = this.gig ? onPitch(ref, () => this.#again()) : () => {};
    this.Context = Context || globalThis.AudioContext || globalThis.webkitAudioContext;
    this.how = { side: 'new', band: true, studio: false, click: false };
    this.levels = {};   // handed to the kit, which is only made at the first sound
    this.speed = 100; this.loop = null;   // `loop` is {from, to}, parts of the section, or all of it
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
    // All the new drums go through one gain, to mix them against the band: the grid's kit, the
    // studio recording of it, and a hit tapped by hand.
    this.master = this.ctx.createGain(); this.master.gain.value = this.levels.master ?? 1; this.master.connect(all);
    for (const [name, level] of Object.entries(audible(this.how))) {
      const g = this.ctx.createGain(); g.gain.value = level; g.connect(name === 'kit' || name === 'cand' ? this.master : all); this.gains[name] = g;
    }
    this.kit = new Kit(this.ctx, this.gains.kit);
    this.kit.levels = this.levels;
    this.kit.load().then((credit) => this.onKit(credit, this.kit.recorded));
    this.direct = this.ctx.createGain(); this.direct.connect(this.master);
  }
  /** A switch: louder or silent, and nothing starts or stops. */
  set(how) {
    this.how = { ...this.how, ...how };
    if (!this.ctx) return;
    for (const [name, level] of Object.entries(audible(this.how))) this.gains[name].gain.setTargetAtTime(level, this.ctx.currentTime, 0.008);
  }
  /** `levels.master` moved. */
  level() { if (this.ctx) this.master.gain.setTargetAtTime(this.levels.master ?? 1, this.ctx.currentTime, 0.02); }
  get shift() { return shiftFor(this.ref, { shift: this.gig }); }
  url(s, side) { return `${songPath(this.ref)}/drums/clip?side=${side}&bar=${s.bar}&beat=${s.beat}${s.all ? '&whole=1' : ''}&v=${s.clips[side]}${this.speed === 100 ? '' : `&speed=${this.speed}`}${this.shift ? `&shift=${this.shift}` : ''}`; }
  /** A recording is another file at another speed, so what plays starts again where it was. */
  setSpeed(speed) { if (speed !== this.speed) { this.speed = speed; this.#again(); } }
  /** Go round a part of the section, or with null the whole of it. */
  setLoop(loop) { this.loop = loop; this.#again(); }
  #again() {
    if (!this.playing) return;
    const at = this.where();
    const inside = !this.loop || (at >= this.loop.from && at < this.loop.to);
    this.play(this.section, inside ? at : this.loop.from).catch((err) => { this.stop(); this.onError(err); });
  }
  async #clip(s, side) {
    if (!(s.clips && s.clips[side])) return null;
    const v = `${s.clips[side]}@${this.speed}@${this.shift}`;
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
  async play(s, from) {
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
  #round(at, from) {
    const s = this.section; const length = (roundLength(s, this.how.side) * 100) / this.speed;
    const first = this.loop ? this.loop.from : 0; const end = (this.loop ? this.loop.to : 1) * length;
    // A place outside what goes round (the start of the section, say) means the start of it.
    const inside = from !== undefined && from >= first && from * length < end;
    const skip = (inside ? from : first) * length;
    const sources = Object.entries(this.sounds).map(([side, buffer]) => {
      const source = this.ctx.createBufferSource(); source.buffer = buffer; source.connect(this.gains[side]);
      source.start(at, skip); source.stop(at + end - skip);
      return source;
    });
    this.before = this.round;
    // `at` is when the section began, or would have: everything is counted from it. `begins` is
    // when this time round is first heard.
    this.round = { at: at - skip, begins: at, length, from: first * length, end, sources, done: new Set() };
  }
  #tick() {
    if (!this.playing || !this.round) return;
    const now = this.ctx.currentTime;
    this.#plan(this.round, now);
    if (now + AHEAD >= this.round.at + this.round.end) { this.#round(this.round.at + this.round.end); this.#plan(this.round, now); }
  }
  #plan(round, now) {
    // Always at the click's pace, whichever side is heard: its band keeps to that too.
    const due = (sec) => {
      const at = (sec * 100) / this.speed; const t = round.at + at;
      return at >= round.from - 0.001 && at < round.end - 0.001 && t >= now - 0.03 && t < now + AHEAD ? t : null;
    };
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
    // The next time round is scheduled a little early: until it is heard, this is still the one
    // before. Not `at`, which for a selection lies that far before the first sound.
    const r = now < this.round.begins && this.before ? this.before : this.round;
    return Math.min(1, Math.max(0, (Math.max(now, r.begins) - r.at) / r.length));
  }
  /** One hit now, for somebody who just made it. While it plays, it is heard in its place. */
  tap(drum, loud) { if (this.playing) return; this.#open(); this.ctx.resume(); this.kit.play(drum, 0, loud, this.direct); }
  close() { this.quiet(); this.stop(); this.loading += 1; if (this.ctx) this.ctx.close().catch(() => {}); this.ctx = null; this.clips.clear(); }
}
