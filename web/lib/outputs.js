// Showing what a piece has produced: lyrics that follow the sound, a drum outline, text,
// pictures. Cards call these; none of them knows which card it is on.
import { rawFetch, fileUrl, ApiError } from '../api.js';
import { h, fill } from './dom.js';
import { button, problem } from './ui.js';
import { audioPlayer, videoPlayer } from './player.js';
import { parseLyrics, cueAt } from './cues.js';
import { clock, clockOf, cueOffset, lyricClock, rulerBar } from './clock.js';
import { outline } from './midi.js';
import { plural } from './state.js';

async function fetchFile(ref, output) {
  const res = await rawFetch(fileUrl(ref, output.path, output.sha256));
  if (!res.ok) throw new ApiError(res.status, null, `${output.label} could not be opened. Try again in a moment.`);
  return res;
}

function loader(ref, output, draw) {
  const el = h('div', { class: 'output' }, h('p', { class: 'loading' }, `Opening ${output.label}`));
  const run = async () => {
    try { await draw(el, await fetchFile(ref, output)); } catch (err) {
      fill(el, problem(err), button('Try again', { onclick: run }));
    }
  };
  run();
  return el;
}

const isLyrics = (path) => /\.(srt|vtt|md)$/i.test(path);

/** Every audio and video output of the whole song, once each, with the clock it runs on. */
export function songMedia(song) {
  const found = new Map();
  // What the lyrics card itself offers (the vocals) comes first.
  for (const piece of [...song.pieces].sort((a, b) => (b.key === 'lyrics') - (a.key === 'lyrics'))) {
    for (const out of piece.outputs || []) {
      if (!['audio', 'video'].includes(out.kind) || found.has(out.path)) continue;
      found.set(out.path, { ...out, clock: clockOf(out.path, piece.key) });
    }
  }
  return [...found.values()];
}

/** Lyrics, readable straight away, with the line being sung lit up while the sound plays. */
export function lyricViewer(song, output, media = songMedia(song)) {
  return loader(song.ref, output, async (el, res) => {
    const text = await res.text();
    const cues = isLyrics(output.path) ? parseLyrics(output.path, text, song.facts) : [];
    if (!cues.length) {
      fill(el, h('h4', {}, output.label), h('pre', { class: 'plain', tabindex: 0, 'aria-label': output.label }, text.trim() || 'This file is empty.'));
      return;
    }
    const lyrics = lyricClock(output.path);
    // Nobody sings along to the stick clicks.
    const usable = media.filter((m) => cueOffset(lyrics, m.clock, song.facts) !== null && !/^render\/(sticks|click)\b/.test(m.path));
    let player = null; let offset = 0; let lit = -1; let handsOff = 0;
    const lines = cues.map((cue, i) => {
      const at = cue.bar ? `bar ${rulerBar(cue.bar, song.facts)}` : clock(cue.start);
      const parts = [h('span', { class: 'cue-at' }, at), h('span', { class: 'cue-text', lang: 'it' }, cue.text)];
      const li = h('li', {}, usable.length && cue.start !== null
        ? h('button', { type: 'button', class: 'cue', onclick: () => player && player.seek(cue.start - offset) }, parts)
        : h('div', { class: 'cue' }, parts));
      li.dataset.i = i;
      return li;
    });
    const box = h('ol', { class: 'cues', tabindex: 0, 'aria-label': `${output.label}, ${plural(cues.length, 'line')}` }, lines);
    for (const name of ['wheel', 'touchmove', 'keydown']) {
      box.addEventListener(name, () => { handsOff = Date.now() + 4000; }, { passive: true });
    }
    const follow = () => {
      const now = cueAt(cues, player.media.currentTime + offset);
      if (now === lit) return;
      lines[lit]?.firstChild.classList.remove('now');
      lines[lit]?.firstChild.removeAttribute('aria-current');
      lit = now;
      if (lit < 0) return;
      lines[lit].firstChild.classList.add('now');
      lines[lit].firstChild.setAttribute('aria-current', 'true');
      if (Date.now() > handsOff) box.scrollTop = lines[lit].offsetTop - box.clientHeight / 2 + lines[lit].clientHeight / 2;
    };
    const stage = h('div', {});
    const choose = (item) => {
      player?.media.pause();
      offset = cueOffset(lyrics, item.clock, song.facts);
      player = item.kind === 'video' ? videoPlayer(song.ref, item) : audioPlayer(song.ref, item);
      let frame = 0;
      const loop = () => { follow(); frame = player.media.paused ? 0 : requestAnimationFrame(loop); };
      player.media.addEventListener('play', () => { if (!frame) loop(); });
      player.media.addEventListener('seeked', follow);
      fill(stage, player.el);
    };
    let picker = null;
    if (usable.length > 1) {
      const select = h('select', { onchange: () => choose(usable[Number(select.value)]) },
        usable.map((m, i) => h('option', { value: i }, m.label)));
      picker = h('label', { class: 'pick' }, 'Read along with', select);
    }
    if (usable.length) choose(usable[0]);
    const why = usable.length ? ''
      : media.length ? 'The lines cannot follow the recording here. To hear them together, open the lyrics with the button above and choose Watch.'
        : 'There is nothing to play yet, so the lines cannot follow the song.';
    fill(el, h('h4', {}, `${output.label}, ${plural(cues.length, 'line')}`), picker, stage, why && h('p', { class: 'quiet' }, why), box);
  });
}

function strip(row, bars) {
  const canvas = h('canvas', { width: Math.max(1, bars) * 4, height: 14, 'aria-hidden': 'true' });
  const ctx = canvas.getContext('2d');
  const most = Math.max(...Object.values(row.perBar), 1);
  ctx.fillStyle = '#b9ccff';
  for (const [bar, count] of Object.entries(row.perBar)) {
    const tall = Math.max(3, Math.round((count / most) * 14));
    ctx.fillRect((bar - 1) * 4, 14 - tall, 3, tall);
  }
  return canvas;
}

export function midiOutline(song, output) {
  return loader(song.ref, output, async (el, res) => {
    let o;
    try { o = outline(await res.arrayBuffer()); } catch { throw new ApiError(422, null, `${output.label} is not a MIDI file this page can read.`); }
    const first = rulerBar(1, song.facts); const last = rulerBar(o.bars, song.facts);
    const head = h('h4', {}, output.label);
    if (o.rows.length) {
      fill(el, h('details', {}, h('summary', {}, `${output.label}, ${plural(o.hits, 'hit')}`), h('p', { class: 'quiet' }, `Reaper bars ${first} to ${last}`),
        h('div', { class: 'scroll', tabindex: 0, role: 'group', 'aria-label': `${output.label}, hits for each drum` },
          h('table', { class: 'midi' },
            h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Drum'), h('th', { scope: 'col' }, 'Hits'), h('th', { scope: 'col' }, 'Where'))),
            h('tbody', {}, o.rows.map((r) => {
              const at = Object.keys(r.perBar).map(Number);
              return h('tr', {}, h('th', { scope: 'row' }, r.name), h('td', {}, r.count), h('td', {}, strip(r, o.bars),
                h('span', { class: 'sr' }, `In ${plural(at.length, 'bar')}, from ${rulerBar(Math.min(...at), song.facts)} to ${rulerBar(Math.max(...at), song.facts)}`)));
            }))))));
    } else if (o.patches.length) {
      fill(el, head, h('ol', { class: 'plain-list' }, o.patches.map((p) => h('li', {},
        `Bar ${rulerBar(p.bar, song.facts)}${p.beat > 1.01 ? ` beat ${Number(p.beat.toFixed(2))}` : ''}: program ${p.number}`))));
    } else fill(el, head, h('p', {}, 'This file has no notes in it.'));
  });
}

export function textOutput(song, output) {
  return loader(song.ref, output, async (el, res) => {
    fill(el, h('h4', {}, output.label), h('pre', { class: 'plain', tabindex: 0, 'aria-label': output.label }, (await res.text()).trim() || 'This file is empty.'));
  });
}

export function imageOutput(song, output) {
  return h('figure', { class: 'video' },
    h('img', { src: fileUrl(song.ref, output.path, output.sha256), alt: output.label, loading: 'lazy' }),
    h('figcaption', {}, output.label));
}

/** The right view for any output. */
export function showOutput(song, output) {
  switch (output.kind) {
    case 'audio': return audioPlayer(song.ref, output).el;
    case 'video': return videoPlayer(song.ref, output).el;
    case 'image': return imageOutput(song, output);
    case 'midi': return midiOutline(song, output);
    case 'text': return isLyrics(output.path) ? lyricViewer(song, output) : textOutput(song, output);
    default: return /\.(ya?ml|txt|json|ass|md)$/i.test(output.path) ? textOutput(song, output)
      : h('p', {}, h('a', { class: 'btn', href: fileUrl(song.ref, output.path, output.sha256), download: output.path.split('/').pop() }, `Download ${output.label}`));
  }
}

/** The one or two things to look at first, and everything else one press away. */
export function leadOutputs(outputs) {
  const heavy = (o) => !['audio', 'video', 'image'].includes(o.kind);
  const lead = [outputs.find((o) => !heavy(o)), outputs.find(heavy)].filter(Boolean);
  return { lead: outputs.filter((o) => lead.includes(o)), rest: outputs.filter((o) => !lead.includes(o)) };
}

export function showOutputs(el, piece, song, { lead, rest } = leadOutputs(piece.outputs || [])) {
  return fill(el, lead.map((o) => showOutput(song, o)), rest.length > 0 && moreFiles(song, rest));
}

/** Other files, each opened only when asked for: a phone should not fetch eight of them. */
function moreFiles(song, rest) {
  const item = (o) => {
    if (o.kind === 'audio') return audioPlayer(song.ref, o).el;
    const box = h('div', {});
    const d = h('details', { ontoggle: () => { if (d.open && !box.childNodes.length) fill(box, showOutput(song, o)); } }, h('summary', {}, o.label), box);
    return d;
  };
  const list = h('div', { class: 'more-list' });
  const d = h('details', { class: 'more', ontoggle: () => { if (d.open && !list.childNodes.length) fill(list, rest.map(item)); } },
    h('summary', {}, plural(rest.length, 'more file')), list);
  return d;
}
