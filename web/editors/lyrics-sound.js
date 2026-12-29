// What the lines are timed against, always spoken of in show time (0 is the first stick click).
// The sound itself may start later (the backing track) or have a clock of its own (the recording).
import { h } from '../lib/dom.js';
import { previewUrl } from '../api.js';
import { preparePreview, solo } from '../lib/player.js';
import { shiftFor, onPitch } from '../lib/pitch.js';
import { songMedia } from '../lib/outputs.js';
import { problem } from '../lib/ui.js';
import { clockMap } from './lyrics-model.js';

/** The whole recording, stretched onto the click: in step with the new drums. */
const ON_CLICK = 'practice/original-aligned.wav';

/** The sounds that help: the recording on the click, the backing track, the singing, other mixes.
 *  A stretched recording that is not current is not among them. */
export function choices(song) {
  const base = (song.pieces.find((p) => p.key === 'backing')?.outputs || []).find((o) => o.label === 'Backing track')?.path;
  const media = songMedia(song);
  const onClick = song.on_click?.path === ON_CLICK;
  const rank = (m) => (m.path === ON_CLICK ? (onClick ? 0 : 9) : m.path === base ? 1 : /^stems\/vocals\./.test(m.path) ? 2
    : m.path.startsWith('source/') && !onClick ? 3 : m.path.startsWith('render/') ? 4 : 9);
  return media
    .filter((m) => m.kind === 'audio' && rank(m) < 9 && !/^render\/(sticks|click)\b/.test(m.path))
    .map((m) => ({ ...m, isBase: m.path === base, clock: m.path.startsWith('render/') ? 'base' : m.clock }))
    .sort((a, b) => rank(a) - rank(b));
}

/** What plays without being asked for: the sound that is on the click, or nothing. The others
 *  are there to be chosen by name. */
export const defaultSound = (song, sounds) => sounds.find((s) => s.path === song.on_click?.path) || null;

/**
 * One player. `lag` is how late the sound reaches the ear (wireless headphones), in seconds:
 * what somebody taps on was played that long ago.
 */
export function sound(ref, { onChange = () => {}, say = () => {} } = {}) {
  const media = h('audio', { preload: 'none' });
  media.preservesPitch = true; media.webkitPreservesPitch = true;
  solo(media);
  let item = null; let map = clockMap([[0, 0]]); let ready = false; let busy = null; let rate = 1; let lag = 0;
  let loop = null; let lead = null; let turn = 0; let wanted = 0; let shift = 0; let gone = false;

  const start = () => map.toShow(0);
  const end = () => (Number.isFinite(media.duration) ? map.toShow(media.duration) : null);
  const playing = () => lead !== null || (!media.paused && !media.ended);
  function now({ heard = false } = {}) {
    if (lead) return lead.from + ((performance.now() - lead.at) / 1000) * rate;
    if (!ready) return wanted;
    // Waiting before the sound begins: the file can only stand at its first moment.
    if (media.paused && map.toMedia(wanted) < 0 && media.currentTime < 0.01) return wanted;
    return map.toShow(media.currentTime - (heard && !media.paused ? lag * rate : 0));
  }
  /** Forget the copy that is loaded: the next one is fetched at `wanted`. */
  function drop() { turn += 1; ready = false; busy = null; stopLead(); media.pause(); media.removeAttribute('src'); media.load(); }
  async function load() {
    if (ready && item && shift !== shiftFor(ref, item)) { wanted = now(); drop(); }   // switched meanwhile
    if (ready) return true;
    if (!item) return false;
    if (busy) return busy;
    shift = shiftFor(ref, item);
    const mine = turn; const url = previewUrl(ref, item.path, item.sha256, shift);
    busy = (async () => {
      try {
        const ok = await preparePreview(url, { onWait: () => say('Getting this ready to play. The first time takes a minute.'), alive: () => mine === turn });
        if (!ok || mine !== turn) return false;
        media.src = url; media.playbackRate = rate; media.defaultPlaybackRate = rate;
        await new Promise((resolve, reject) => {
          media.addEventListener('loadedmetadata', resolve, { once: true });
          media.addEventListener('error', () => reject(new Error('media')), { once: true });
          media.preload = 'auto'; media.load();
        });
        if (mine !== turn) return false;
        media.playbackRate = rate; ready = true; say('');
        media.currentTime = Math.max(0, map.toMedia(wanted));
        onChange();
        return true;
      } catch (err) {
        if (mine === turn) say(err.name === 'ApiError' ? problem(err) : 'This will not play here. Try again, or choose another sound.');
        return false;
      } finally { if (mine === turn) busy = null; }
    })();
    return busy;
  }
  function seek(to) {
    wanted = Math.max(0, to);
    stopLead();
    if (ready) media.currentTime = Math.min(Math.max(0, map.toMedia(wanted)), media.duration || Infinity);
    onChange();
  }
  function stopLead() { if (!lead) return; clearTimeout(lead.timer); lead = null; media.pause(); media.muted = false; }
  /** Play from `from`, or from where it is. With `whole`, the count-in passes in silence first. */
  async function play(from = null, { whole = false } = {}) {
    if (from !== null) { wanted = Math.max(0, from); if (ready) seek(wanted); }
    if (!await load()) return false;
    const at = from === null ? now() : wanted;
    stopLead();
    if (whole && at < start() - 0.05) {
      // Started without a voice now, while the press still counts as permission on a phone.
      media.muted = true; media.currentTime = 0;
      lead = { from: at, at: performance.now(), timer: setTimeout(() => {
        lead = null; media.currentTime = 0; media.muted = false; if (media.paused) media.play().catch(() => {}); onChange();
      }, ((start() - at) / rate) * 1000) };
    }
    try { await media.play(); } catch (err) {
      stopLead();
      if (err.name === 'NotAllowedError') say('Ready now. Press Play again.');
      else if (err.name !== 'AbortError') say('This will not play here. Try again, or choose another sound.');
      return false;
    }
    onChange();
    return true;
  }
  function pause() { const at = now(); stopLead(); media.pause(); wanted = at; onChange(); }
  /** Call on every frame while something plays: keeps a loop going. */
  function tick() {
    if (!loop || !playing()) return;
    const at = now();
    if (at >= loop[1] || at < loop[0] - 1) media.currentTime = Math.max(0, map.toMedia(loop[0]));
  }
  // The song's pitch switch: the same moment at the other pitch, playing on if it was.
  onPitch(ref, () => {
    if (!item || !ready || shift === shiftFor(ref, item)) return;
    const at = now(); const was = playing();
    drop(); wanted = at; onChange();
    if (was) play();      // paused, the next Play or seek fetches it
  }, () => !gone);
  for (const name of ['play', 'pause', 'ended', 'seeked']) media.addEventListener(name, () => onChange());
  media.addEventListener('timeupdate', () => { if (document.hidden) tick(); });
  media.addEventListener('error', () => { if (!ready) return; wanted = now(); ready = false; stopLead(); say('The connection dropped. Press Play to go on.'); onChange(); });

  return {
    media, play, pause, seek, now, tick, playing, start, end, load,
    toggle: (options) => (playing() ? pause() : play(null, options)),
    get item() { return item; }, get map() { return map; }, get ready() { return ready; },
    get rate() { return rate; }, set rate(next) { if (lead) pause(); rate = next; media.playbackRate = next; media.defaultPlaybackRate = next; },
    get lag() { return lag; }, set lag(next) { lag = next; },
    set loop(next) { loop = next; }, get loop() { return loop; },
    /** Another sound, or the same one somewhere else in the show. Stays at the same moment. */
    choose(next, pairs) {
      const at = now(); const same = item && next && item.path === next.path && item.sha256 === next.sha256 && shift === shiftFor(ref, next);
      pause(); map = clockMap(pairs); wanted = at;
      if (same) { if (ready) media.currentTime = Math.max(0, map.toMedia(at)); return; }
      item = next; ready = false; busy = null; turn += 1; media.removeAttribute('src'); media.load(); say('');
    },
    /** When a tap happened, in show time: the page may have been busy since. */
    momentOf(event) {
      const late = event?.timeStamp ? Math.min(0.5, Math.max(0, (performance.now() - event.timeStamp) / 1000)) : 0;
      return now({ heard: true }) - (playing() ? late * rate : 0);
    },
    destroy() { gone = true; turn += 1; stopLead(); media.pause(); media.removeAttribute('src'); media.load(); },
  };
}
