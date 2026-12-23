// The sound under the by-ear tools. The recording is unpacked in memory and played from there,
// with the click laid on the same clock: an <audio> element cannot say to the millisecond where
// it is, and a click that is 30 ms off says the tempo is wrong when it is not.
import { rawFetch, previewUrl, API, ApiError } from '../api.js';
import { preparePreview } from '../lib/player.js';
import { shiftFor } from '../lib/pitch.js';
import { heard } from './arrangement-rules.js';

const RATE = 32000;                 // half the memory of the real thing, enough to judge a hi-hat
const PEAKS = 200;                  // a second
const MOST = 24 * 1024 * 1024;      // about twenty minutes; a phone would run out of memory
const AHEAD = 0.25;

let context = null;                 // one for the whole site: browsers allow only a few
let last = null;                    // the recording that was open last, so coming back is instant

function audio() {
  if (!context) {
    context = new AudioContext({ latencyHint: 'interactive' });
    // An iPhone on silent plays music but not this, unless it is told that this is music.
    try { if (navigator.audioSession) navigator.audioSession.type = 'playback'; } catch { /* older */ }
  }
  return context;
}

/** Where an output is fetched from at the song's pitch now, and the name it is kept under. */
export function soundAddress(ref, output) {
  const shift = shiftFor(ref, output);
  return { key: `${ref} ${output.path} ${output.sha256} ${shift}`, url: previewUrl(ref, output.path, output.sha256, shift) };
}

/** {sound, peaks, seconds, key} of an output at the song's pitch; `say` hears what is going on. */
export async function openSound(ref, output, { say = () => {}, alive = () => true } = {}) {
  const { key, url } = soundAddress(ref, output);
  if (last && last.key === key) return last;
  say('Getting the recording');
  const ready = await preparePreview(url, { alive, onWait: () => say('Getting this ready. The first time takes a minute.') });
  if (!ready) return null;
  const res = await rawFetch(url.slice(url.indexOf(API)));
  if (!res.ok) throw new ApiError(res.status, null, 'The recording could not be opened. Try again in a moment.');
  if (Number(res.headers.get('content-length')) > MOST) throw new ApiError(413, null, 'This recording is too long to open here. Choose another one.');
  let data;
  try { data = await res.arrayBuffer(); } catch { throw new ApiError(0, { error: 'offline' }, 'The connection dropped while the recording was coming. Try again.'); }
  if (!alive()) return null;
  say('Drawing the recording');
  let full;
  try { full = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(data); } catch { throw new ApiError(422, null, 'This recording cannot be opened here. It may be damaged, or this browser cannot play it.'); }
  const sound = mono(full);
  last = { key, sound, peaks: peaksOf(sound.getChannelData(0), full.sampleRate), seconds: full.duration };
  return last;
}

function mono(full) {
  if (full.numberOfChannels === 1) return full;
  const out = new AudioBuffer({ length: full.length, sampleRate: full.sampleRate, numberOfChannels: 1 });
  const to = out.getChannelData(0); const n = full.numberOfChannels;
  for (let c = 0; c < n; c += 1) { const from = full.getChannelData(c); for (let i = 0; i < to.length; i += 1) to[i] += from[i] / n; }
  return out;
}

export function peaksOf(samples, rate) {
  const size = rate / PEAKS; const out = new Float32Array(Math.ceil(samples.length / size)); let top = 0;
  for (let p = 0; p < out.length; p += 1) {
    let most = 0;
    for (let i = Math.floor(p * size), end = Math.min(samples.length, Math.floor((p + 1) * size)); i < end; i += 1) { const v = Math.abs(samples[i]); if (v > most) most = v; }
    out[p] = most; if (most > top) top = most;
  }
  if (top > 0) for (let p = 0; p < out.length; p += 1) out[p] /= top;
  return out;
}
export const PEAK_RATE = PEAKS;

function tick(high) {
  const ctx = audio(); const buffer = ctx.createBuffer(1, Math.round(ctx.sampleRate * 0.04), ctx.sampleRate);
  const to = buffer.getChannelData(0);
  for (let i = 0; i < to.length; i += 1) { const t = i / ctx.sampleRate; to[i] = Math.sin(2 * Math.PI * (high ? 1760 : 1175) * t) * Math.exp(-t * 130); }
  return buffer;
}

/** Plays a recording, a click, or both. Behaves enough like an <audio> element for `solo()`. */
export class Ear extends EventTarget {
  constructor() { super(); this.sound = null; this.seconds = 60; this.grid = null; this.clicking = true; this.loop = null; this.at = 0; this.playing = false; this.nodes = new Set(); }

  /** `sound` may be null: then there is only the click, for `seconds`. */
  use(sound, seconds) { this.pause(); this.sound = sound; this.seconds = seconds; this.at = Math.min(this.at, seconds); }

  /** Where the file is now, as heard: the loudspeaker is a little behind the clock. */
  get now() {
    if (!this.playing) return this.at;
    const t = Math.max(0, context.currentTime - (context.outputLatency || 0) - this.began);
    return Math.min(this.seconds, heard(this.at, this.used, t, t + 0.001)[0].from);
  }

  async play() {
    const ctx = audio();
    await ctx.resume();
    if (this.playing) this.pause();
    if (this.at >= this.seconds - 0.05) this.at = 0;
    if (this.loop && (this.at < this.loop.from - 0.001 || this.at >= this.loop.to)) this.at = this.loop.from;
    this.used = this.loop && { ...this.loop, to: Math.min(this.loop.to, this.seconds) };
    this.began = ctx.currentTime + 0.06; this.done = 0; this.playing = true;
    this.out = ctx.createGain(); this.out.connect(ctx.destination);
    if (this.sound) {
      const node = ctx.createBufferSource(); node.buffer = this.sound;
      if (this.used) { node.loop = true; node.loopStart = this.used.from; node.loopEnd = this.used.to; }
      const level = ctx.createGain(); level.gain.value = 0.8;
      node.connect(level).connect(this.out); node.start(this.began, this.at); this.nodes.add(node);
    }
    this.ticks = [tick(true), tick(false)];
    this.timer = setInterval(() => this.lay(), 50);
    this.lay();
    this.dispatchEvent(new Event('play'));
  }

  /** Put down the clicks of the next moment. */
  lay() {
    const t = context.currentTime - this.began;
    if (!this.used && this.at + t >= this.seconds) { this.pause(); this.at = this.seconds; this.dispatchEvent(new Event('pause')); return; }
    const until = Math.max(0, t) + (document.hidden ? 1.5 : AHEAD);
    if (this.grid && this.clicking) {
      for (const part of heard(this.at, this.used, this.done, until)) {
        for (let k = Math.ceil(this.grid.beatAt(part.from) - 1e-6); ; k += 1) {
          const at = this.grid.timeAt(k);
          if (!(at < Math.min(part.to, this.seconds) - 1e-6)) break;
          this.click(this.began + part.after + at - part.from, ((k % this.grid.num) + this.grid.num) % this.grid.num === 0);
        }
      }
    }
    this.done = Math.max(this.done, until);
  }

  click(when, first) {
    const node = context.createBufferSource(); const level = context.createGain();
    node.buffer = this.ticks[first ? 0 : 1]; level.gain.value = first ? 0.7 : 0.45;
    node.connect(level).connect(this.out); node.start(Math.max(when, context.currentTime));
    this.nodes.add(node); node.onended = () => this.nodes.delete(node);
  }

  pause() {
    if (!this.playing) return;
    this.at = this.now; this.playing = false; clearInterval(this.timer);
    for (const node of this.nodes) { node.onended = null; try { node.stop(); } catch { /* over */ } }
    this.nodes.clear(); this.out.disconnect();
    this.dispatchEvent(new Event('pause'));
  }

  /** Something about the sound changed: carry on from here with it. */
  async again() { if (this.playing) { this.pause(); await this.play(); } }

  async seek(seconds) {
    const was = this.playing; this.pause();
    this.at = Math.max(0, Math.min(this.seconds, seconds));
    this.dispatchEvent(new Event('seeked'));
    if (was) await this.play();
  }
}
