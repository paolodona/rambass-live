// The player beside the song title: the sound, its sections, and which Reaper bar is sounding.
import { h, fill } from './dom.js';
import { audioPlayer } from './player.js';
import { waveform } from './waveform.js';
import { songMedia } from './outputs.js';
import { onClick } from './onclick.js';
import { countInSeconds, rulerBar, markedBar1 } from './clock.js';
import { songPath } from '../api.js';
import { makeGrid, signature, toBar, toBeats } from '../editors/arrangement-rules.js';

/** Beats <-> seconds in this file, or null where one steady tempo does not hold. `known` is what
 *  /arrangement says and the bar 1s marked on this device. */
export function songClock(song, output, { recording, tempo_changes: changes, barOne = {} }) {
  const bpm = Number(song.facts?.bpm);
  if (!output || !(bpm > 0) || changes?.length) return null;
  const { path } = output;
  const measured = recording?.anchors?.length && (path.startsWith('stems/') || path === `source/${recording.source}`);
  const marked = barOne[path] ?? (output.clock === 'recording' ? markedBar1({ barOne }) : undefined);
  const start = marked ?? (output.clock === 'show' ? countInSeconds(song.facts) : 0);
  return makeGrid({ bpm, ...signature(song.facts), barOne: start, anchors: measured && marked === undefined ? recording.anchors : [] });
}

const inOrder = (song) => [...(song.sections || [])].sort((a, b) => a.bar - b.bar || (a.beat || 1) - (b.beat || 1));

export function sayPlace(grid, seconds, song) {
  if (!grid) return '';
  const k = Math.floor(grid.beatAt(seconds) + 0.02);
  const at = toBar(k, grid.num);
  if (at.bar < 1) return 'Before the song';
  const part = inOrder(song).findLast((s) => toBeats(s, grid.num) <= k);
  return `Bar ${rulerBar(at.bar, song.facts)} beat ${at.beat}${part ? ` · ${part.name}` : ''}`;
}

export function sectionBlocks(grid, song, seconds) {
  if (!grid) return [];
  const all = inOrder(song); const bars = Number(song.facts?.bars);
  const last = bars > 0 ? Math.min(seconds, grid.timeAt(bars * grid.num)) : seconds;
  return all.map((s, i) => {
    const start = Math.max(0, grid.timeAt(toBeats(s, grid.num)));
    const end = i + 1 < all.length ? grid.timeAt(toBeats(all[i + 1], grid.num)) : last;
    return { id: `part-${i}`, label: s.name, start, end: Math.max(start + 0.1, end), move: 'none', tone: i % 6 };
  });
}

/** {el, update(song)}. Stays on the page while the pieces under it change. */
export function songPlayer(first, ctx) {
  let song = first; let known = {}; let output = null; let player = null; let picture = null; let grid = null;
  const where = h('p', { class: 'now-where', role: 'status' });
  const stage = h('div', { class: 'now-stage' });
  const el = h('div', { class: 'now' }, stage, where);
  const byEar = () => ctx.drafts.get(`${song.ref}.byear`)?.barOne || {};
  const say = () => { where.textContent = player ? sayPlace(grid, player.media.currentTime || 0, song) : ''; };
  let frame = 0;
  const run = () => { say(); frame = player.media.paused || !el.isConnected ? 0 : requestAnimationFrame(run); };

  function place() {
    grid = songClock(song, output, { ...known, barOne: byEar() });
    // Far past any file: the picture cuts the last block where the sound ends.
    const end = grid && Number(song.facts.bars) > 0 ? grid.timeAt(song.facts.bars * grid.num) : 3600;
    picture?.setOverlays(sectionBlocks(grid, song, end));
    say();
  }

  function update(next) {
    song = next;
    const found = onClick(song);
    // Nothing on the click: say why rather than play something that is not.
    const why = !found && songMedia(song).length ? song.on_click?.why || '' : '';
    el.hidden = !found && !why;
    if (!found) { player?.media.pause(); picture?.destroy(); picture = null; player = null; output = null; grid = null; fill(stage, why && h('p', { class: 'quiet' }, why)); where.textContent = ''; }
    if (found && (found.path !== output?.path || found.sha256 !== output?.sha256 || found.shift !== output?.shift)) {
      player?.media.pause(); picture?.destroy();
      output = found;
      player = audioPlayer(song.ref, output);
      picture = waveform({ ref: song.ref, path: output.path, sha256: output.sha256, label: output.label,
        onSeek: (t) => player.seek(t),
        onSelect: (id) => { const part = sectionBlocks(grid, song, 3600).find((b) => b.id === id); if (part) player.seek(part.start); } });
      picture.setMedia(player.media);
      player.media.addEventListener('play', () => { if (!frame) frame = requestAnimationFrame(run); });
      for (const name of ['pause', 'seeked', 'timeupdate']) player.media.addEventListener(name, say);
      fill(stage, player.el, picture.el);
    }
    if (output) place();
  }

  update(song);
  if (songMedia(song).length) {
    ctx.api(`${songPath(song.ref)}/arrangement`).then((found) => { known = found || {}; if (output) place(); }, () => {});
  }
  return { el, update };
}
