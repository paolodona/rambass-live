// One song: how far it is, then a card per piece with its next step and what is there already.
import { h, fill, keepFocus } from '../lib/dom.js';
import { mark, stateTag, button, act, toast } from '../lib/ui.js';
import { shown, STATES, SHORT, list, person, isMe, when, plural, rowLine } from '../lib/state.js';
import { api, songPath, piecePath } from '../api.js';
import { songHref } from '../lib/route.js';
import { drafts } from '../lib/drafts.js';
import { cardFor } from '../cards/index.js';
import { comments } from '../lib/comments.js';
import { historyPanel } from '../lib/history.js';
import { uploader } from '../lib/upload.js';

/** A card's inside is drawn again only when this changes, so a comment never stops the music. */
export function cardSignature(piece, song) {
  return JSON.stringify([piece.state, piece.fingerprint, piece.outputs, song.version, song.facts, song.sections, song.recording,
    song.pieces.map((p) => p.outputs)]);
}

/** The one button a card leads with. */
export function primaryAction(piece, song, ctx, card) {
  if (piece.state === 'approved') return null;
  const own = card.action && card.action(piece, song, ctx);
  if (own) return own;
  if (piece.state === 'needs_listen') return { label: 'Approve', run: () => ctx.approve(piece) };
  if (!piece.claimed_by) return { label: "I'm on it", run: () => ctx.claim(piece, true) };
  return null;
}

export async function songScreen(root, route, app) {
  let song = await api(songPath(route.ref));
  const ctx = {
    api, me: app.me, drafts,
    async refresh() {
      const next = await api(songPath(route.ref));
      if (!root.isConnected || !app.current(route)) return;
      song = next;
      draw();
    },
    async approve(piece, done = true) {
      await api(piecePath(song.ref, piece.key, 'approval'), { method: done ? 'PUT' : 'DELETE', json: { fingerprint: piece.fingerprint } });
      toast(done ? `${piece.title} approved` : 'Approval undone');
      await ctx.refresh();
    },
    async claim(piece, mine) {
      await api(piecePath(song.ref, piece.key, 'claim'), { method: mine ? 'PUT' : 'DELETE' });
      toast(mine ? "The others can see you're on it" : 'You are off it');
      await ctx.refresh();
    },
    /** Draw the inside of one card again, from the song as it is now: after an editor was closed. */
    redraw(key) {
      const piece = song.pieces.find((p) => p.key === key); const c = cards.get(key);
      if (!piece || !c || !root.isConnected) return;
      c.signature = null;
      drawCard(piece);
    },
  };

  const head = h('div', { class: 'song-head' });
  const rail = h('nav', { class: 'rail', 'aria-label': 'Pieces of this song' });
  const stack = h('div', { class: 'cards' });
  const cards = new Map();
  const history = historyPanel(song, ctx);
  fill(root, head, h('div', { class: 'song' }, rail, h('div', {}, stack, history)));

  function drawHead() {
    const left = song.total - song.approved;
    const f = song.facts || {};
    const facts = [Number(f.bpm) > 0 && `${f.bpm} BPM`, f.time_signature, f.key && `key ${f.key}`,
      Number(f.bars) > 0 && plural(Number(f.bars), 'bar'), Number(f.count_in_bars) > 0 && `${f.count_in_bars}-bar count-in`].filter((x) => x && song.pieces.some((p) => p.key === 'facts'));
    const step = (to, word) => {
      return to && h('a', { class: 'step', href: songHref(to) }, word);
    };
    keepFocus(head, () => fill(head,
      h('nav', { class: 'steps', 'aria-label': 'Songs' }, h('a', { class: 'step', href: '#/' }, 'All songs'),
        step(song.prev, 'Previous song'), step(song.next, 'Next song')),
      h('h1', { tabindex: -1 }, song.title),
      h('p', { class: 'lead' }, !song.total ? 'This song is left out of the set, so it needs nothing.'
        : left > 0 ? `${song.approved} of ${song.total} pieces approved, ${left} to go.` : 'Every piece is approved. This song is ready for the gig.'),
      facts.length > 0 && h('p', { class: 'quiet' }, facts.join(', '))));
  }

  function drawRail() {
    keepFocus(rail, () => fill(rail, h('ul', {}, song.pieces.map((p) => h('li', {},
      h('a', { href: songHref(song.ref, p.key), 'data-focus': `rail-${p.key}`, class: `s-${shown(p)}`,
        onclick: (event) => { event.preventDefault(); jump(p.key); } },
      mark(shown(p)), h('span', { class: 'rail-name' }, SHORT[p.key] || p.title),
      h('span', { class: 'rail-state' }, STATES[shown(p)].word)))))));
  }

  function drawCard(piece) {
    let c = cards.get(piece.key);
    if (!c) {
      c = { side: h('div', { class: 'card-side' }), body: h('div', { class: 'card-body' }), talk: h('div', { class: 'card-talk' }), up: uploader() };
      c.el = h('section', { class: 'card', id: `piece-${piece.key}`, 'aria-labelledby': `title-${piece.key}` }, c.side, c.body, c.talk);
      cards.set(piece.key, c);
    }
    const card = cardFor(piece.key);
    const state = shown(piece);
    c.el.className = `card s-${state}`;
    const slot = h('div', { class: 'slot' });
    const run = (fn) => (event) => act(event.currentTarget, slot, fn, { onReload: ctx.refresh });
    const main = primaryAction(piece, song, ctx, card);
    const mine = isMe(piece.claimed_by, app.me);
    const undo = piece.state === 'approved';
    // A piece that waits for a file leads with sending it.
    // Not when the card can make it right here: then sending a file is for who has one already.
    const lead = piece.upload && !card.makes && ['missing', 'in_progress'].includes(piece.state);
    const quiet = lead || (card.makes && main?.label === "I'm on it");
    c.up.draw(piece, song, ctx, { lead });
    keepFocus(c.side, () => fill(c.side,
      h('div', { class: 'card-top' }, h('h2', { id: `title-${piece.key}`, tabindex: -1 }, piece.title), stateTag(state)),
      piece.next_action && !undo && h('p', { class: 'next' }, piece.next_action),
      list(piece.blocked_by).map((why) => h('p', { class: 'notice bad' }, why)),
      list(piece.warnings).map((w) => h('p', { class: 'notice' }, w)),
      piece.summary && h('p', { class: 'quiet' }, piece.summary),
      undo && h('p', { class: 'quiet' }, piece.approved_by ? `Approved by ${person(piece.approved_by)}, ${when(piece.approved_at)}.` : 'Approved.'),
      piece.claimed_by && !undo && h('p', { class: 'claim' }, mine ? "You're on it." : `${person(piece.claimed_by)} is on it. You can still help.`),
      h('div', { class: 'buttons' }, lead && c.up.el,
        main && button(main.label, { class: quiet ? '' : 'primary', 'data-focus': `${piece.key}-main`, 'aria-describedby': `title-${piece.key}`, onclick: run(() => main.run(c.body)) }),
        undo && button('Undo approval', { 'data-focus': `${piece.key}-main`, 'aria-describedby': `title-${piece.key}`, onclick: run(() => ctx.approve(piece, false)) }),
        mine && !undo && button("I'm off it", { 'data-focus': `${piece.key}-claim`, onclick: run(() => ctx.claim(piece, false)) }),
        !undo && !piece.claimed_by && main && main.label !== "I'm on it"
          && button("I'm on it", { 'data-focus': `${piece.key}-claim`, onclick: run(() => ctx.claim(piece, true)) }), !lead && c.up.el),
      slot, driveLine(piece.drive)));
    keepFocus(c.talk, () => fill(c.talk, comments(piece, song, ctx)));

    const signature = cardSignature(piece, song);
    if (signature !== c.signature) {
      c.signature = signature;
      // What somebody opened stays open: "Done." in a box that just closed is not read.
      const folds = () => [...c.body.querySelectorAll('details')].map((d) => [d, d.querySelector('summary')?.textContent]);
      const opened = new Set(folds().filter(([d]) => d.open).map(([, name]) => name));
      keepFocus(c.body, () => {
        try { card.render(c.body, piece, song, ctx); } catch (err) {
          console.error(err);
          fill(c.body, h('p', { class: 'notice bad' }, 'This card could not be shown. Load the page again.'));
        }
        for (const [d, name] of folds()) if (opened.has(name)) d.open = true;
      });
    }
    c.body.hidden = !c.body.childNodes.length;
    return c.el;
  }

  function draw() {
    drawHead();
    drawRail();
    const els = song.pieces.map(drawCard);
    // Moving an element restarts nothing only if it does not move: attach once, in order.
    if (els.length !== stack.children.length || els.some((el, i) => stack.children[i] !== el)) stack.replaceChildren(...els);
  }

  function jump(key) {
    const c = cards.get(key);
    if (!c) return false;
    c.el.scrollIntoView({ block: 'start' });
    c.side.querySelector('h2').focus({ preventScroll: true });
    return true;
  }

  draw();
  return { title: `${song.title}, ${rowLine(song)}`, refresh: ctx.refresh,
    focus: () => (route.piece ? jump(route.piece) : false), jump };
}

function driveLine(drive) {
  const words = { waiting: 'Waiting to be copied to Google Drive.', failed: 'The copy to Google Drive did not work. The site keeps trying; the file here is safe.', synced: 'Also in Google Drive.' };
  const text = drive && words[drive.state];
  return text ? h('p', { class: `quiet drive-${drive.state}` }, text) : null;
}
