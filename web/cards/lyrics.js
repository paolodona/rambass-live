// The words, to read. Everything that changes or plays them is in the editor, one button away.
import { h, fill } from '../lib/dom.js';
import { act, button, problem, toast } from '../lib/ui.js';
import { api, songPath } from '../api.js';
import { songMedia } from '../lib/outputs.js';
import { jobWidget } from '../lib/jobs.js';
import { draftKey, openLyrics } from '../editors/lyrics-editor.js';
import * as m from '../editors/lyrics-model.js';

const VERB = { missing: 'Type or paste the words', in_progress: 'Go on with the lyrics' };
const written = (piece) => (piece.outputs || []).some((o) => o.kind === 'text');

function edit(el, piece, song, ctx) {
  return openLyrics(song, ctx, { onClose: () => {
    if (!el.isConnected) return;
    ctx.redraw('lyrics');      // not `piece`: what was saved in there is newer
    document.querySelector('[data-focus=lyrics-main]')?.focus();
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

/** The whole song as a text: a blank line between verses, and no times. */
function words(song, ctx) {
  const el = h('div', {}, h('p', { class: 'loading' }, 'Opening the words'));
  const open = async () => {
    try {
      const data = await ctx.api(`${songPath(song.ref)}/lyrics`);
      const text = m.toWords([...m.fromServer(data.cues), ...data.waiting.map((line) => m.line(line))]);
      fill(el, text ? h('pre', { class: 'ly-text', lang: 'it' }, text) : h('p', { class: 'quiet' }, data.broken || 'No lines yet.'));
    } catch (err) { fill(el, problem(err), button('Try again', { onclick: open })); }
  };
  open();
  return el;
}

export function render(el, piece, song, ctx) {
  if (song.no_words && song.title_only) { fill(el, noWords(song, ctx, false)); return; }
  const kept = ctx?.drafts?.get(draftKey(song.ref));
  fill(el, kept && h('p', { class: 'notice' }, 'You have changes that are not saved for the band yet.'),
    written(piece) ? words(song, ctx)
      : [canListen(song) && h('div', { class: 'ly-listen' }, listenJob(song, ctx).el), VERB[piece.state] && noWords(song, ctx, true)]);
}

/** The card's first button, also once the piece is done. `el` is the card's inside. */
export function editor(piece, song, ctx) {
  const kept = ctx?.drafts?.get(draftKey(song.ref));
  if (song.no_words && song.title_only) return null;
  return { label: kept ? 'Go on editing' : VERB[piece.state] || 'Edit lyrics',
    quiet: !kept && piece.state === 'missing' && canListen(song), run: (el) => edit(el, piece, song, ctx) };
}
