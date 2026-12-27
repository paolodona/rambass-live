// The words: written from the recording by the computer, corrected in the editor, and read by the
// singer from the teleprompter. The lines themselves can be read right here.
import { h, fill } from '../lib/dom.js';
import { act, button, toast } from '../lib/ui.js';
import { api, songPath } from '../api.js';
import { songMedia, showOutputs } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';
import { draftKey, openLyrics } from '../editors/lyrics-editor.js';
import { prompterPanel } from '../editors/lyrics-prompter.js';

const VERB = { missing: 'Type or paste the words', in_progress: 'Go on with the lyrics' };
const timed = (piece) => (piece.outputs || []).some((o) => o.label === 'Lyrics');

function edit(el, piece, song, ctx) {
  return openLyrics(song, ctx, { onClose: () => {
    if (!el.isConnected) return;
    ctx.redraw('lyrics');      // not `piece`: what was saved in there is newer
    (el.querySelector('[data-focus=lyrics-open]') || document.querySelector('[data-focus=lyrics-main]'))?.focus();
  } });
}

/** Nothing to sing: said by a person, and taken back the same way. */
function noWords(song, ctx, says) {
  const slot = h('div', { class: 'slot' });
  const btn = button(says ? 'This song has no words' : 'It has words after all', { 'data-focus': 'lyrics-none', onclick: () => act(btn, slot, async () => {
    await ctx.api(`${songPath(song.ref)}/no-words`, { method: 'PUT', json: { base_version: song.version, no_words: says } });
    toast(says ? 'Saved: no words in this song' : 'The words can be written again');
    await ctx.refresh();
  }, { onReload: ctx.refresh }) });
  return h('div', { class: 'ly-none' }, btn, slot);
}

/** Can the computer listen to this song at all? */
export const canListen = (song) => songMedia(song).some((o) => o.kind === 'audio' && o.clock === 'recording');

/** One press: the voice is split off first when it is not yet, then the words are written, and
 *  the site makes the subtitles and the teleprompter of them. */
export function listenJob(song, ctx, more = {}) {
  const alone = songMedia(song).some((o) => /^stems\/vocals\./.test(o.path));
  return jobWidget({ ref: song.ref, kind: 'lyrics_draft', ctx, label: 'Write the lyrics from the recording', again: 'Listen again',
    params: async () => {
      // Without it the whole mix is listened to, with more mistakes. Better than nothing.
      if (!alone) await api(`${songPath(song.ref)}/jobs`, { method: 'POST', json: { kind: 'stems', params: {} } }).catch(() => {});
      return {};
    },
    onDone: async () => { await ctx.refresh(); setTimeout(() => ctx.refresh().catch(() => {}), 3000); }, ...more });
}

export function render(el, piece, song, ctx) {
  // Only the words lead: the viewer brings its own player, with the vocals among the choices.
  const outputs = piece.outputs || [];
  const words = outputs.find((o) => o.kind === 'text');
  const lead = words ? [words] : outputs.slice(0, 1);
  showOutputs(el, piece, song, { lead, rest: outputs.filter((o) => !lead.includes(o)) });
  if (song.no_words && song.title_only) { el.append(noWords(song, ctx, false)); return; }
  if (timed(piece)) {
    const box = h('div', {});
    const fold = h('details', { class: 'tp-fold', ontoggle: () => { if (fold.open && !box.childNodes.length) fill(box, prompterPanel(song, ctx)); } },
      h('summary', {}, 'Teleprompter'), box);
    el.append(fold);
  } else {
    if (canListen(song)) {
      el.prepend(h('div', { class: 'ly-listen' }, listenJob(song, ctx).el,
        h('p', { class: 'quiet' }, 'Makes the subtitles for the video and the lines for the teleprompter. Some words will be wrong: correct them once, and both follow.')));
    }
    if (VERB[piece.state]) el.append(noWords(song, ctx, true));
  }
  const kept = ctx?.drafts?.get(draftKey(song.ref));
  // While there is work to do, the card's own first button leads here.
  if (!kept && VERB[piece.state]) return;
  el.prepend(h('div', { class: 'ly-way-in' },
    kept && h('p', { class: 'notice' }, 'You have lyrics here that are not saved for the band yet.'),
    button(kept ? 'Go on where you were' : 'Change the words or the times',
      { 'data-focus': 'lyrics-open', onclick: () => edit(el, piece, song, ctx) })));
}

export function action(piece, song, ctx) {
  const label = VERB[piece.state];
  return label ? { label, quiet: piece.state === 'missing' && canListen(song), run: (el) => edit(el, piece, song, ctx) } : null;
}
