// Playing a song's audio and video. Audio comes from the preview endpoint, which may answer
// 202 while the small copy is still being made, and an <audio> element cannot see a 202: so
// the first press asks, waits if it has to, and only then hands the address to the element.
import { rawFetch, previewUrl, fileUrl, API, ApiError } from '../api.js';
import { h } from './dom.js';
import { problem } from './ui.js';
import { clock } from './clock.js';

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/** Resolves when the preview can be played. `onWait` runs each time it is not ready yet. */
export async function preparePreview(url, { onWait = () => {}, delay = 2000, tries = 150, alive = () => true } = {}) {
  for (let i = 0; i < tries && alive(); i += 1) {
    const res = await rawFetch(url.slice(url.indexOf(API)), { headers: { Range: 'bytes=0-1' } });
    if (res.status === 200 || res.status === 206) {
      if (res.body) res.body.cancel().catch(() => {});
      return true;
    }
    if (res.status !== 202) {
      let body = null;
      try { body = await res.json(); } catch { /* not ours */ }
      throw new ApiError(res.status, body, (body && body.message) || 'This file could not be opened for listening.');
    }
    onWait();
    await wait(delay);
  }
  if (!alive()) return false;
  throw new ApiError(504, null, 'This file is taking very long to get ready. Come back in a few minutes.');
}

const PLAY = 'M8 5.5v13l10-6.5z';
const PAUSE = 'M7 6h2.5v12H7zM14.5 6H17v12h-2.5z';
const playing = new Set();
/** One thing at a time: starting a player stops the others. */
export function solo(media) {
  playing.add(media);
  media.addEventListener('play', () => { for (const m of playing) if (m !== media) m.pause(); });
}
export function stopAll() {
  for (const m of playing) m.pause();
  playing.clear();
}

/** What has been done to the pitch of what is playing, or '' when there is nothing to say. */
export function pitchLine({ shift, pitch_unknown: unknown } = {}) {
  if (unknown) return 'Original pitch: nobody has said in Song facts what this recording is tuned to.';
  if (!shift) return '';
  const steps = Math.abs(shift) / 2;
  const much = steps === 0.5 ? 'half a step' : `${steps} step${steps > 1 ? 's' : ''}`;
  return `Shifted ${much} ${shift < 0 ? 'down' : 'up'} to match the gig.`;
}

/**
 * An audio player for one output. Returns {el, media, seek(seconds)}; `media` emits the usual
 * events, so a card can follow along with it.
 */
export function audioPlayer(ref, output) {
  const media = h('audio', { preload: 'none' });
  solo(media);
  let shift = output.shift || 0;
  const address = () => previewUrl(ref, output.path, output.sha256, shift);
  const note = h('p', { class: 'player-note', role: 'status' });
  const time = h('span', { class: 'player-time' }, '0:00');
  const bar = h('input', { type: 'range', min: 0, max: 0, step: 0.1, value: 0, disabled: true,
    'aria-label': `Position in ${output.label}` });
  const label = h('span', { class: 'player-verb' }, 'Play');
  const icon = h('path', { d: PLAY });
  const toggle = h('button', { type: 'button', class: 'player-go', 'data-focus': `play-${output.path}` },
    h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true', class: 'mark play' }, icon),
    label, h('span', { class: 'sr' }, ` ${output.label}`));
  const el = h('div', { class: 'player' }, toggle,
    h('div', { class: 'player-main' }, h('span', { class: 'player-name' }, output.label), bar), time, note, media);
  const said = h('span', {}, pitchLine(output));
  const swap = output.shift ? h('button', { type: 'button', class: 'btn small', 'data-focus': `pitch-${output.path}` }, 'Hear the original pitch') : null;
  if (said.textContent) el.append(h('p', { class: 'player-note' }, said, swap && [' ', swap]));
  swap?.addEventListener('click', () => {
    shift = shift ? 0 : output.shift;
    said.textContent = shift ? pitchLine(output) : 'Original pitch, not the one of the gig.';
    swap.textContent = shift ? 'Hear the original pitch' : 'Hear it at the gig pitch';
    // The other copy is another file: it is fetched at the next press of Play.
    media.pause(); ready = false; turn += 1; busy = false;
    media.removeAttribute('src'); media.load?.(); note.textContent = '';
  });
  let ready = false; let busy = false; let turn = 0;

  async function load() {
    if (ready || busy) return ready;
    busy = true;
    note.replaceChildren();
    const mine = turn; const url = address();
    try {
      const ok = await preparePreview(url, {
        onWait: () => { note.textContent = 'Getting this ready to play. The first time takes a minute.'; },
        alive: () => el.isConnected && mine === turn,
      });
      if (mine !== turn) return false;
      ready = ok;
      if (ready) { media.src = url; note.textContent = ''; }
    } catch (err) { if (mine === turn) note.replaceChildren(problem(err)); }
    busy = false;
    return ready;
  }
  async function play() {
    if (!await load()) return;
    try { await media.play(); } catch (err) {
      // A phone refuses to start sound long after the tap that asked for it.
      if (err.name === 'NotAllowedError') note.textContent = 'Ready now. Press Play again.';
      else if (err.name !== 'AbortError') note.textContent = 'This file will not play here. Try again, or use another browser.';
    }
  }
  toggle.addEventListener('click', () => (media.paused ? play() : media.pause()));
  const paint = () => {
    label.textContent = media.paused ? 'Play' : 'Pause';
    icon.setAttribute('d', media.paused ? PLAY : PAUSE);
    toggle.classList.toggle('on', !media.paused);
  };
  media.addEventListener('play', paint);
  media.addEventListener('pause', paint);
  media.addEventListener('ended', paint);
  media.addEventListener('loadedmetadata', () => {
    if (Number.isFinite(media.duration)) { bar.max = media.duration; bar.disabled = false; }
  });
  media.addEventListener('timeupdate', () => {
    const total = Number.isFinite(media.duration) ? ` of ${clock(media.duration)}` : '';
    time.textContent = clock(media.currentTime) + total;
    if (document.activeElement !== bar || !media.paused) bar.value = media.currentTime;
    bar.setAttribute('aria-valuetext', time.textContent);
  });
  media.addEventListener('error', () => { if (ready) { ready = false; note.textContent = 'The connection dropped. Press Play to try again.'; paint(); } });
  bar.addEventListener('input', () => { media.currentTime = Number(bar.value); });

  async function seek(seconds) {
    if (!await load()) return;
    const go = () => { media.currentTime = Math.max(0, seconds); };
    if (media.readyState >= 1) go(); else media.addEventListener('loadedmetadata', go, { once: true });
    await play();
  }
  return { el, media, seek };
}

export function videoPlayer(ref, output) {
  const media = h('video', { controls: true, playsinline: true, preload: 'metadata', 'aria-label': output.label,
    src: fileUrl(ref, output.path, output.sha256) });
  solo(media);
  const note = h('p', { class: 'player-note', role: 'status' });
  media.addEventListener('error', () => { note.textContent = 'This video will not play here. Load the page again, or try another browser.'; });
  const seek = async (s) => { media.currentTime = Math.max(0, s); try { await media.play(); } catch { /* its own controls are there */ } };
  return { el: h('figure', { class: 'video' }, media, h('figcaption', {}, output.label), note), media, seek };
}

