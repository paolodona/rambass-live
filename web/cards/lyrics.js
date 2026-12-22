// The words, readable right here, following the sound when something lines up with them, and the
// way into the editor.
import { h } from '../lib/dom.js';
import { act, button, toast } from '../lib/ui.js';
import { songPath } from '../api.js';
import { showOutputs } from '../lib/outputs.js';
import { draftKey, openLyrics } from '../editors/lyrics-editor.js';

const VERB = { missing: 'Write the words', in_progress: 'Go on with the lyrics' };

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
  return h('div', { class: 'ly-none' }, says && h('p', { class: 'quiet' }, 'Nobody sings here? Then the screen only needs a title card.'), btn, slot);
}

export function render(el, piece, song, ctx) {
  // Only the words lead: the viewer brings its own player, with the vocals among the choices.
  const outputs = piece.outputs || [];
  const words = outputs.find((o) => o.kind === 'text');
  const lead = words ? [words] : outputs.slice(0, 1);
  showOutputs(el, piece, song, { lead, rest: outputs.filter((o) => !lead.includes(o)) });
  if (song.no_words && song.title_only) { el.append(noWords(song, ctx, false)); return; }
  if (VERB[piece.state] && !outputs.some((o) => o.label === 'Lyrics')) el.append(noWords(song, ctx, true));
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
  return label ? { label, run: (el) => edit(el, piece, song, ctx) } : null;
}
