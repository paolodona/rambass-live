// The screen behind the band, three ways: the words alone, the song's look drawn live from the
// lines as they are now, and the video that was made, which is what the gig plays.
import { h, fill } from '../lib/dom.js';
import { fileUrl, songPath } from '../api.js';
import { jobWidget } from '../lib/jobs.js';
import { drawWall } from '../lib/looks/wall.js';
import { FONTS } from '../lib/looks/fonts.js';
import { lyricStage } from './lyrics-stage.js';
import { fullScreen } from './lyrics-watch-full.js';

const KEY = 'lyrics.screen';
const MODES = [['text', 'Text'], ['design', 'Design'], ['video', 'Video']];
let lettering = null;
/** The looks' letters, fetched once, when the first design is drawn. */
function letters() {
  lettering ||= Promise.all(Object.entries(FONTS).map(async ([name, file]) => {
    try { const face = new FontFace(name, `url(/web/fonts/${file})`); await face.load(); document.fonts.add(face); } catch { /* another typeface */ }
  }));
  return lettering;
}

/** What `drawWall` takes, from the editor's lines (milliseconds, some with no time yet). */
export function wallSong(song, data, cues) {
  return {
    ref: song.ref, title: data.screen.title, bpm: song.facts.bpm, countIn: data.count_in,
    lines: cues.filter((c) => c.start !== null).map((c) => ({ start: c.start / 1000, end: (c.end ?? c.start + 2000) / 1000, text: c.text })),
  };
}

/** The video the gig would play, and what the song page says of it. */
export function videoOf(song) {
  const piece = song.pieces.find((p) => p.key === 'video') || {};
  const output = (piece.outputs || []).find((o) => o.kind === 'video' && !/-(draft|card)\.\w+$/.test(o.path)) || null;
  return { output, warnings: output ? piece.warnings || [] : [] };
}

/** `{el, show(seconds, cues, playing), stop(), mode}`. With `only`, that one view and no switch. */
export function lyricScreen(song, ctx, data, { only = null } = {}) {
  const view = h('div', {});
  const picker = h('div', { class: 'seg', role: 'group', 'aria-label': 'What the screen shows' });
  const el = h('div', { class: 'ly-screens' }, !only && picker, view);
  let mode = only || ctx.drafts?.get(KEY) || 'design';
  let at = [0, [], false]; let paint = () => {}; let film = null; let turn = 0;

  const framed = (node, ...under) => {
    const screen = h('div', { class: 'ly-screen' }, node);
    fill(view, screen, h('div', { class: 'buttons' }, fullScreen(screen)), under);
  };
  function text() {
    const stage = lyricStage(song.ref, data);
    fill(view, stage.el, h('div', { class: 'buttons' }, fullScreen(stage.el)));
    paint = (seconds, cues) => stage.show(seconds, cues);
  }
  function design() {
    const canvas = h('canvas', { width: 1280, height: 720, role: 'img', 'aria-label': 'The song\'s design with the words' });
    const pen = canvas.getContext?.('2d');
    framed(canvas, h('p', { class: 'quiet' }, 'The design with the words as they are here, saved or not.'));
    paint = (seconds, cues) => { if (pen?.save) drawWall(pen, wallSong(song, data, cues), seconds); };
    letters().then(() => paint(...at), () => {});
  }
  async function video() {
    const mine = turn;
    fill(view, h('p', { class: 'loading' }, 'Looking for the video'));
    let now = song;
    try { now = await ctx.api(songPath(song.ref)) || song; } catch { /* what was known when this opened */ }
    if (mine !== turn) return;
    const { output, warnings } = videoOf(now);
    // Made again while this is open: look again.
    const make = jobWidget({ ref: song.ref, kind: 'video', label: 'Make the video', again: 'Make the video again', ctx, primary: !output || warnings.length > 0,
      onDone: () => { ctx.refresh?.(); show('video'); } }).el;
    const said = warnings.map((w) => h('p', { class: 'notice bad' }, w));
    if (!output) {
      fill(view, h('p', {}, 'No video yet. It is made from the saved words, so save first.'), make);
      return;
    }
    film = h('video', { src: fileUrl(song.ref, output.path, output.sha256), playsinline: true, preload: 'auto' });
    film.muted = true;
    framed(film, said, h('p', { class: 'quiet' }, 'The file the gig plays. Changes you have not saved and made again are not in it.'), make);
    paint = (seconds, _cues, playing) => {
      const off = film.currentTime - seconds;
      if (playing && seconds < (film.duration || Infinity)) {
        if (film.paused) { film.currentTime = Math.max(0, seconds); film.play?.()?.catch?.(() => {}); }
        else if (Math.abs(off) > 0.25) film.currentTime = seconds;
      } else {
        if (!film.paused) film.pause();
        if (!(Math.abs(off) <= 0.04)) film.currentTime = Math.max(0, seconds);
      }
    };
    paint(...at);
  }
  function show(next) {
    mode = next; turn += 1; film?.pause?.(); film = null; paint = () => {};
    fill(picker, MODES.map(([key, label]) => h('button', { type: 'button', class: 'btn small', 'data-focus': `screen-${key}`, 'aria-pressed': String(key === mode),
      onclick: () => { ctx.drafts?.set(KEY, key); show(key); picker.querySelectorAll('button')[MODES.findIndex(([k]) => k === key)]?.focus(); } }, label)));
    if (mode === 'video') video(); else { (mode === 'text' ? text : design)(); paint(...at); }
  }
  show(mode);
  return {
    el,
    show(seconds, cues, playing = false) { at = [seconds, cues, playing]; paint(...at); },
    stop() { film?.pause?.(); },
    get mode() { return mode; },
  };
}
