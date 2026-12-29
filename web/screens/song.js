// One song: how far it is, then one piece at a time, picked in the rail: its next step and what
// is there already.
import { h, fill, keepFocus } from '../lib/dom.js';
import { mark, stateTag, button, act, toast } from '../lib/ui.js';
import { shown, STATES, SHORT, list, person, isMe, when, plural, rowLine } from '../lib/state.js';
import { api, songPath, piecePath } from '../api.js';
import { songHref } from '../lib/route.js';
import { drafts } from '../lib/drafts.js';
import { keyLine } from '../lib/facts.js';
import { cardFor } from '../cards/index.js';
import { historyPanel } from '../lib/history.js';
import { uploader } from '../lib/upload.js';
import { songPlayer } from '../lib/songplayer.js';
import { pitchSwitch } from '../lib/pitch.js';

/** A card's inside is drawn again only when this changes, so saying you are on it never stops the music. */
export function cardSignature(piece, song) {
  return JSON.stringify([piece.state, piece.studio, piece.fingerprint, piece.outputs, song.version, song.facts, song.sections, song.recording,
    song.pieces.map((p) => p.outputs)]);
}

/** The one button a card leads with. */
export function primaryAction(piece, song, ctx, card) {
  // A card with an editor leads with it, done or not.
  const editor = card.editor?.(piece, song, ctx);
  if (editor) return editor;
  if (piece.state === 'approved') return null;
  const own = card.action && card.action(piece, song, ctx);
  if (own) return own;
  if (piece.state === 'needs_listen') return { label: 'Mark as done', run: () => ctx.approve(piece) };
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
      toast(done ? `${piece.title} is done` : 'No longer marked as done');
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

  const rail = h('nav', { class: 'rail', 'aria-label': 'Pieces of this song' });
  const stack = h('div', { class: 'cards' });
  const cards = new Map();
  const history = historyPanel(song, ctx);
  const title = h('div', { class: 'song-head' });
  const listen = songPlayer(song, ctx);
  /** What the rail offers: the pieces, with Sections after Facts. */
  const entries = () => song.pieces.flatMap((p) => (p.key === 'facts' ? [p.key, 'sections'] : [p.key]));
  const known = (key) => entries().includes(key);
  let selected = known(route.piece) ? route.piece : entries()[0];
  // On a phone in this order, with the rail as a strip that stays at the top; wider, on a grid.
  fill(root, title, rail, listen.el, h('div', { class: 'song-main' }, stack));
  /** The strip slides sideways: the open piece is never out of sight. Moves the strip only. */
  function slide() {
    const on = rail.querySelector('[aria-current]');
    if (on && rail.scrollWidth > rail.clientWidth) rail.scrollLeft = on.offsetLeft - (rail.clientWidth - on.offsetWidth) / 2;
  }

  function drawHead() {
    const left = song.total - song.approved;
    const f = song.facts || {};
    const facts = [Number(f.bpm) > 0 && `${f.bpm} BPM`, f.time_signature, keyLine(f),
      Number(f.bars) > 0 && plural(Number(f.bars), 'bar')].filter((x) => x && song.pieces.some((p) => p.key === 'facts'));
    const step = (to, word, arrow) => to && h('a', { class: 'step', href: songHref(to), 'aria-label': `${word} song` }, word === 'Next' ? [h('span', { class: 'step-word' }, `${word} `), arrow] : [arrow, h('span', { class: 'step-word' }, ` ${word}`)]);
    listen.update(song);
    keepFocus(title, () => fill(title,
      h('nav', { class: 'steps', 'aria-label': 'Songs' }, h('a', { class: 'step step-all', href: '#/' }, 'All songs'),
        step(song.prev, 'Previous', '‹'), step(song.next, 'Next', '›')),
      h('h1', { tabindex: -1 }, song.title),
      (!song.total || left <= 0) && h('p', { class: 'lead' }, !song.total ? 'This song is left out of the set, so it needs nothing.' : 'Every piece is done. This song is ready for the gig.'),
      h('p', { class: 'quiet' }, [left > 0 && `${song.approved} of ${song.total} pieces done`, ...facts].filter(Boolean).join(', ')),
      // One for the whole song: every player on the page, and in the editors over it, obeys it.
      pitchSwitch(song)));
  }

  function drawRail() {
    const item = (key, state, name, word) => h('li', {},
      h('a', { href: songHref(song.ref, key), 'data-focus': `rail-${key}`, class: `s-${state}`,
        'aria-current': key === selected ? 'true' : undefined,
        onclick: (event) => { event.preventDefault(); select(key); } },
      mark(state), h('span', { class: 'rail-name' }, name), h('span', { class: 'rail-state' }, word)));
    keepFocus(rail, () => fill(rail, h('ul', {}, entries().map((key) => {
      if (key === 'sections') { const s = sectionsState(); return item(key, s.state, 'Sections', s.word); }
      const p = song.pieces.find((x) => x.key === key);
      return item(key, shown(p), SHORT[key] || p.title, STATES[shown(p)].word);
    }))));
    slide();
  }

  /** Sections are approved with the facts, so they only say how many there are. */
  function sectionsState() {
    const n = (song.sections || []).length;
    const approved = song.pieces.find((p) => p.key === 'facts')?.state === 'approved';
    return { state: !n ? 'missing' : approved ? 'approved' : 'needs_listen', word: n ? `${n} marked` : 'Not marked' };
  }

  function cardFrame(key, more = []) {
    let c = cards.get(key);
    if (!c) {
      c = { side: h('div', { class: 'card-side' }), body: h('div', { class: 'card-body' }), out: h('div', { class: 'card-out' }), up: uploader() };
      c.el = h('section', { class: 'card', id: `piece-${key}`, 'aria-labelledby': `title-${key}` }, c.side, c.body, c.out, more);
      cards.set(key, c);
    }
    c.el.hidden = key !== selected;
    return c;
  }

  /** The card's inside, built when somebody looks: a hidden card loads nothing and has no width. */
  function drawBody(c, card, piece) {
    const signature = cardSignature(piece, song);
    if (c.el.hidden || signature === c.signature) return;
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

  function drawSections() {
    const c = cardFrame('sections');
    const { state } = sectionsState();
    c.el.className = `card wide s-${state}`;
    fill(c.side, h('div', { class: 'card-top' }, h('h2', { id: 'title-sections', tabindex: -1 }, 'Sections')));
    drawBody(c, cardFor('sections'), { key: 'sections', state, outputs: [] });
    return c.el;
  }

  function drawCard(piece) {
    const c = cardFrame(piece.key, piece.key === 'facts' ? history : []);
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
    const quiet = lead || main?.quiet || (card.makes && main?.label === "I'm on it");
    c.up.draw(piece, song, ctx, { lead });
    keepFocus(c.side, () => fill(c.side,
      h('div', { class: 'card-top' }, h('h2', { id: `title-${piece.key}`, tabindex: -1 }, piece.title), stateTag(state)),
      piece.next_action && !undo && !card.editor && h('p', { class: 'next' }, piece.next_action),
      list(piece.blocked_by).map((why) => h('p', { class: 'notice bad' }, why)),
      list(piece.warnings).map((w) => h('p', { class: 'notice' }, w)),
      piece.summary && piece.key !== 'facts' && !card.editor && h('p', { class: 'quiet' }, piece.summary),
      undo && h('p', { class: 'quiet' }, piece.approved_by ? `Marked as done by ${person(piece.approved_by)}, ${when(piece.approved_at)}.` : 'Done.'),
      piece.claimed_by && !undo && h('p', { class: 'claim' }, mine ? "You're on it." : `${person(piece.claimed_by)} is on it. You can still help.`),
      h('div', { class: 'buttons' }, lead && c.up.el,
        main && button(main.label, { class: quiet ? '' : 'primary', 'data-focus': `${piece.key}-main`, 'aria-describedby': `title-${piece.key}`, onclick: run(() => main.run(c.body)) }),
        card.editor && piece.state === 'needs_listen' && button('Mark as done', { 'data-focus': `${piece.key}-done`, 'aria-describedby': `title-${piece.key}`, onclick: run(() => ctx.approve(piece)) }),
        undo && button('Not done after all', { 'data-focus': `${piece.key}-${card.editor ? 'undo' : 'main'}`, 'aria-describedby': `title-${piece.key}`, onclick: run(() => ctx.approve(piece, false)) }),
        mine && !undo && button("I'm off it", { 'data-focus': `${piece.key}-claim`, onclick: run(() => ctx.claim(piece, false)) }),
        !undo && !piece.claimed_by && main && main.label !== "I'm on it"
          && button("I'm on it", { 'data-focus': `${piece.key}-claim`, onclick: run(() => ctx.claim(piece, true)) }), !lead && c.up.el),
      // All well is not worth a line on every card; waiting and failing are.
      slot, piece.drive?.state !== 'synced' && driveLine(piece.drive, Boolean(driveLinks(piece)))));
    keepFocus(c.out, () => fill(c.out, driveLinks(piece)));

    drawBody(c, card, piece);
    c.body.hidden = !c.body.childNodes.length;
    return c.el;
  }

  function draw() {
    if (!known(selected)) selected = entries()[0];
    drawHead();
    drawRail();
    const els = entries().map((key) => (key === 'sections' ? drawSections() : drawCard(song.pieces.find((p) => p.key === key))));
    // Moving an element restarts nothing only if it does not move: attach once, in order.
    if (els.length !== stack.children.length || els.some((el, i) => stack.children[i] !== el)) stack.replaceChildren(...els);
  }

  /** Nothing goes on sounding from a card that is out of sight. */
  function hush(key) {
    const c = cards.get(key);
    if (!c) return;
    for (const tag of ['audio', 'video']) for (const m of c.el.querySelectorAll(tag)) m.pause?.();
    cardFor(key).leave?.(c.body);
  }

  function select(key) {
    if (!known(key)) return false;
    if (key !== selected) {
      hush(selected);
      selected = key;
      if (cardFor(key).again && cards.get(key)) cards.get(key).signature = null;
      draw();
      // The address keeps up, so loading the page again comes back here. No hashchange from this.
      globalThis.history?.replaceState?.(null, '', songHref(song.ref, key));
      // Somebody far down a long piece starts the next one at its top.
      const c = cards.get(key);
      if (c.el.getBoundingClientRect?.().top < 60) c.el.scrollIntoView({ block: 'start' });
    }
    return true;
  }

  /** From a link: show the piece and take the reader to it. */
  function jump(key) {
    if (!select(key)) return false;
    const c = cards.get(key);
    c.el.scrollIntoView({ block: 'start' });
    c.side.querySelector('h2').focus({ preventScroll: true });
    return true;
  }

  draw();
  return { title: `${song.title}, ${rowLine(song)}`, refresh: ctx.refresh,
    focus: () => (route.piece ? jump(route.piece) : false), jump };
}

/** At the foot of a card: what it has put in Google Drive, and the folder it works in. */
function driveLinks(piece) {
  const links = list(piece.drive_links).filter((l) => /^https:\/\/drive\.google\.com\//.test(l.url));
  if (!links.length) return null;
  return h('p', { class: 'quiet' }, 'In Google Drive: ', links.map((l, i) => [i > 0 && ', ',
    h('a', { href: l.url, target: '_blank', rel: 'noopener', 'data-focus': `${piece.key}-drive-${i}` },
      l.kind === 'folder' ? `${l.name} folder` : l.name)]));
}

/** `linked`: the card ends with links to the files, which says "it is there" better. */
export function driveLine(drive, linked) {
  const words = { waiting: 'Waiting to be copied to Google Drive.', failed: 'The copy to Google Drive did not work. The site keeps trying; the file here is safe.', synced: 'Also in Google Drive.' };
  const text = drive && !(linked && drive.state === 'synced') && words[drive.state];
  return text ? h('p', { class: `quiet drive-${drive.state}` }, text) : null;
}
