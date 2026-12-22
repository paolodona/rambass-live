// Comments on one piece. A comment being typed survives everything but sending it.
import { h } from './dom.js';
import { button, act, toast } from './ui.js';
import { person, isMe, when, plural } from './state.js';
import { piecePath } from '../api.js';

const open = new Set();

export function comments(piece, song, ctx) {
  const key = `${song.ref}.${piece.key}.comment`;
  const items = piece.comments || [];
  const slot = h('div', { class: 'slot' });
  const text = h('textarea', { rows: 2, id: `say-${piece.key}`, maxlength: 4000, value: ctx.drafts.get(key) || '',
    'data-focus': key, oninput: () => (text.value ? ctx.drafts.set(key, text.value) : ctx.drafts.clear(key)) });
  const send = button('Add comment', { type: 'submit', 'data-focus': `${key}-send` });
  const form = h('form', { class: 'say', onsubmit: async (event) => {
    event.preventDefault();
    if (!text.value.trim()) { text.focus(); return; }
    await act(send, slot, async () => {
      await ctx.api(piecePath(song.ref, piece.key, 'comments'), { method: 'POST', json: { text: text.value.trim() } });
      ctx.drafts.clear(key);
      toast('Comment added');
      await ctx.refresh();
    }, { kept: 'Your comment is still here.', onReload: ctx.refresh });
  } }, h('label', { for: `say-${piece.key}` }, `Comment on ${piece.title.toLowerCase()}`), text, send);
  const rows = items.map((c) => {
    const who = c.author ?? c.by ?? c.name ?? c.email;
    const mine = c.mine ?? c.own ?? isMe(c.author_email ?? c.email ?? who, ctx.me);
    const del = mine && button('Delete', { class: 'small', 'aria-label': 'Delete my comment', onclick: () => act(del, slot, async () => {
      await ctx.api(`/comments/${encodeURIComponent(c.id)}`, { method: 'DELETE' });
      toast('Comment deleted');
      await ctx.refresh();
    }) });
    return h('li', {}, h('p', { class: 'said' }, c.text), h('p', { class: 'quiet' },
      `${person(c.author_name || who) || 'Somebody'}, ${when(c.created_at)}`), del);
  });
  const details = h('details', { class: 'comments', open: open.has(key) || items.length > 0 || Boolean(text.value),
    ontoggle: () => (details.open ? open.add(key) : open.delete(key)) },
  h('summary', { 'data-focus': `${key}-open` }, items.length ? plural(items.length, 'comment') : 'Add a comment'),
  items.length > 0 && h('ul', { class: 'plain-list' }, rows), form, slot);
  return details;
}
