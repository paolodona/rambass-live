// The drum part, one section at a time: listen to the original, listen to the new part, fix what
// is wrong on the grid, say that it is right, next. Full screen, because a grid needs the room.
//
// Changes are kept here (and as a draft in this browser) until somebody presses Save. They go to
// the server together, which writes them into the song; then the MIDI is made again from that.
import { h, fill, keepFocus } from '../lib/dom.js';
import { act, button, confirmDialog, problem, toast } from '../lib/ui.js';
import { stopAll } from '../lib/player.js';
import { pitchSwitch } from '../lib/pitch.js';
import { jobWidget } from '../lib/jobs.js';
import { recordingUpload } from '../lib/recording.js';
import { person, plural } from '../lib/state.js';
import { songPath } from '../api.js';
import { DRUMS, drumName, inOrder } from '../lib/kit.js';
import { BATCH, DrumModel, FRAME, HATS, bandNotice, copyPick, dueAt, gridRows, sayBeat, loopSpan } from './drums-model.js';
import { DrumPlayer, SPEEDS, onOneClock } from './drums-player.js';
import { drumLevels } from './drums-levels.js';
import { drumGrid, loudness, outlineOf, GRIDS } from './drums-grid.js';
import { inTurn, keepQueue } from './drums-saves.js';

export const draftKey = (ref) => `${ref}.drums`;
const noteKey = (ref) => `${ref}.drums.note`;
/** Every drum on the grid, or only the song's: how this browser likes it, for all songs. */
const KIT_VIEW = 'drums.kit';
const FIRST = ['crash', 'ride', 'hihat_open', 'hihat_closed', 'tom_high', 'tom_mid', 'tom_low', 'snare', 'kick'];
const BASIC = ['crash', 'hihat_open', 'hihat_closed', 'snare', 'kick'];
const LEVELS = [['Very soft', 30], ['Soft', 55], ['Normal', 80], ['Loud', 105], ['Very loud', 127]];
/** What the button says for each job that gets the band under the new part lined up. */
const BAND_JOB = { align_warp: 'Line the band up', align_fit: 'Find the beats', stems: 'Split off the drums', drums_transcribe: 'Write out the drums' };
const WHAT = { 'missing-hit': 'Added', 'extra-hit': 'Taken out', 'swap-hit': 'Changed', 'wrong-instrument': 'Wrong drum', timing: 'Timing', velocity: 'Loudness', other: 'Remark' };
const option = (value, label, now) => h('option', { value, selected: value === now }, label);
const select = (label, options, now, onchange, more = {}) => h('label', { class: 'dr-field' }, h('span', {}, label), h('select', { ...more, onchange: (e) => onchange(e.currentTarget.value, e.currentTarget) }, options.map(([v, l]) => option(v, l, now))));
let open = null;

/** Open the grid over the page. `scratch`: begin with an empty one. */
export function openDrums(song, ctx, { scratch = false } = {}) {
  if (open) return open;
  stopAll();
  const { ref } = song; const base = `${songPath(ref)}/drums`;
  // Hits somebody tapped into an empty grid and did not save: that is where they go on.
  if (ctx.drafts.get(draftKey(ref))) scratch = true;
  const at = (path = '') => `${base}${path}${scratch && !path ? '?scratch=true' : ''}`;
  const st = { page: null, model: null, at: 0, side: 'original', band: true, click: false, studio: false, together: true, picked: null, grid: 0, extra: new Set(), show: ctx.drafts.get(KIT_VIEW) ? 'kit' : '', waves: new Map(), notice: null, busy: false, looked: 0, jobs: [] };
  const player = new DrumPlayer(ref, { shift: song.pitch?.shift,
    hits: (x) => st.model.due(x.all ? st.model.whole() : x),
    clicks: (s) => s.bars.flatMap((b) => Array.from({ length: b.beats }, (_, i) => ({ at: b.start - s.start + i * b.beat_seconds, one: !i }))).filter((c) => c.at > -0.001 && c.at < s.duration - 0.001),
    onState: () => { paintPlay(); cancelAnimationFrame(frame); frame = requestAnimationFrame(follow); },
    onKit: (credit, recorded) => { st.credit = credit; st.own = recorded; if (open && st.model) draw(); },
    onError: (err) => say(problem(err)),
  });
  // Place -1 is "All", the whole song as one.
  const s = () => (st.at < 0 ? st.model.whole() : st.model.sections[st.at]);
  const first = () => (st.model.sections.length > 1 ? -1 : 0);
  /** The section a change belongs to: in "All", the one the place falls in. */
  const home = (at) => (s().all ? st.model.home(at.bar, at.beat) || s() : s());
  const volumes = drumLevels(ref, player.levels, (drum) => player.tap(drum, st.model.usual(drum)),
    async (levels, replace) => (await ctx.api(`${base}/levels`, { method: 'PUT', json: { levels, replace } })).levels,
    (err) => say(problem(err)), () => player.level());
  const countIn = () => st.page.count_in_bars;
  const ruler = (bar) => bar + countIn();
  const can = (side) => Boolean(st.page.audio[side]?.available);

  // the frame ------------------------------------------------------------------------------
  const body = h('div', { class: 'dr-body' }, h('p', { class: 'loading' }, 'Loading'));
  const status = h('div', { class: 'dr-said', role: 'status' });
  const dialog = h('dialog', { class: 'drums', 'aria-labelledby': 'dr-title' },
    // The song's own switch, over the song page it covers: the band moves, the drums never do.
    h('header', { class: 'dr-top' }, h('h1', { id: 'dr-title' }, song.title, h('span', { class: 'dr-what' }, ': drums')), pitchSwitch(song), button('Close', { class: 'small', onclick: () => leave() })), body);
  document.body.append(dialog);
  dialog.showModal();
  document.documentElement.classList.add('drums-open');
  history.pushState({ drums: true }, '');
  const back = () => close();
  const keys = (event) => globalKey(event);
  const hide = () => { if (document.hidden) player.stop(); };
  const resize = () => grid.resize();
  addEventListener('popstate', back); addEventListener('hashchange', back); addEventListener('resize', resize);
  document.addEventListener('visibilitychange', hide);
  dialog.addEventListener('keydown', keys);
  dialog.addEventListener('cancel', (event) => { event.preventDefault(); if (st.picked) { st.picked = null; draw(); } else leave(); });
  function leave() { history.back(); }
  function close() {
    if (!open) return;
    open = null; player.close(); removeEventListener('beforeunload', unsent); st.jobs.forEach((j) => j.destroy());
    removeEventListener('popstate', back); removeEventListener('hashchange', back); removeEventListener('resize', resize);
    document.removeEventListener('visibilitychange', hide);
    document.documentElement.classList.remove('drums-open');
    dialog.close(); dialog.remove();
    ctx.redraw?.('drums');
    ctx.refresh().catch(() => {});
    document.querySelector('[data-focus="drums-open"]')?.focus();
  }
  open = { close, dialog };

  const say = (...what) => fill(status, ...what);
  let frame = 0;
  const grid = drumGrid({
    look: () => ({ section: s(), subdivision: steps(), countIn: countIn(), drums: drumsHere(), fixed: (d) => !st.page.instruments.includes(d),
      hits: st.model.hits(s(), { gone: true }), picked: st.picked, wave: st.waves.get(s().clips.ref), waveNote: can('ref') ? '' : null, loop: player.loop }),
    onAdd: (at) => change(() => { const loud = st.model.usual(at.drum); st.model.set(home(at), at, loud, others(at)); player.tap(at.drum, loud); st.picked = st.model.hits(s()).find((x) => x.bar === at.bar && x.beat === at.beat && x.drum === at.drum) || null; clear(); }),
    onPick: (hit) => { if (hit.loud) player.tap(hit.drum, hit.loud); st.picked = hit; draw(); clear(); },
    onKey: gridKey, onHear: (drum) => player.tap(drum, st.model.usual(drum)),
    onSeek: (part) => { if (player.loop && (part < player.loop.from || part >= player.loop.to)) loopOn(null); side('original'); play(part); },
    onLoop: (loop) => { loopOn(loop); if (!player.playing) play(); },
    onMove: (hit, to) => change(() => { st.model.move(home(hit), hit, to, others(hit)); const drum = to.drum || hit.drum; player.tap(drum, hit.loud); st.picked = st.model.hits(s()).find((x) => x.bar === to.bar && x.beat === to.beat && x.drum === drum) || null; }),
  });
  /** Steps to a beat on screen: the song's own until a finer or a wider grid is asked for. */
  const steps = () => st.grid || st.page.subdivision;
  function drumsHere(show = st.show) {
    // The drums of this section and the ones every part has; the rest of the kit on request.
    return gridRows(show, { always: [...st.extra, ...(st.page.start === 'recording' ? BASIC : FIRST)],
      here: st.model.hits(s(), { gone: true }).map((x) => x.drum), song: st.model.drums(), kit: st.page.instruments });
  }
  /** Which rows: '' the section's, 'song' the part's, 'kit' every drum. */
  function showRows(show) {
    st.show = show;
    if (show === 'kit') ctx.drafts.set(KIT_VIEW, true); else ctx.drafts.clear(KIT_VIEW);
    draw();
  }
  const clear = () => requestAnimationFrame(() => { if (open && st.picked) grid.clear(box.bottom.getBoundingClientRect().top); });
  const others = (at) => (st.together ? st.model.twins(home(at)) : []);

  // the frame's parts; drawn again on their own ---------------------------------------------
  const box = {};
  for (const name of ['nav', 'play', 'help', 'same', 'keep', 'hit', 'tools', 'notes', 'foot', 'behind', 'whole']) box[name] = h('div', { class: `dr-${name}` });
  const slot = h('div', { class: 'slot' });
  box.bottom = h('div', { class: 'dr-bottom' }, status, box.hit, slot, box.foot);

  const load = (how) => inTurn(() => read(how));
  async function read({ fresh = false } = {}) {
    try {
      const page = await ctx.api(at());
      if (!open) return;
      if (page.needs && !page.start) { needs(page); return; }
      const first = !st.model;
      st.page = page;
      if (first) {
        const draft = ctx.drafts.get(draftKey(ref));
        st.model = new DrumModel(page, draft);
        volumes.use(page.levels);
        if (st.model.dirty) st.notice = h('p', { class: 'notice' }, 'These are changes from before that were not saved yet. Look them over, then save.');
        else ctx.drafts.clear(draftKey(ref));
        st.at = Math.max(0, page.sections.findIndex((x) => !x.done));
        if (!can('ref')) st.side = 'new';
        const parts = { ...box, grid: grid.el, volumes: volumes.el };
        fill(body, ...FRAME.map((name) => parts[name]));
        whole();
        go(st.at);
      } else st.model.setPage(page);
      if (fresh) st.making = false;
      if (Object.keys(st.model.parts).length) await preview();
      draw();
    } catch (err) { if (st.model) say(problem(err)); else fill(body, problem(err), button('Try again', { onclick: () => load() })); }
  }

  /** Nothing to correct yet: what has to happen, and the button for it. */
  function needs(page) {
    const kind = page.needs.kind;
    const job = kind && jobWidget({ ref, kind, ctx, label: kind === 'stems' ? 'Split off the drums' : 'Write out the drums',
      params: kind === 'stems' ? { only_drums: true } : {}, onDone: () => load({ fresh: true }) });
    if (job) st.jobs.push(job);
    fill(body, h('div', { class: 'dr-needs' }, h('h2', { tabindex: -1 }, 'There is no drum part yet'), h('p', { class: 'lead' }, page.needs.message),
      job && job.el, !page.recording && song.recording && recordingUpload(body, song, ctx, { lead: true, key: 'drums-recording', onDone: () => { if (open) load(); } }), h('h3', {}, 'Or write it yourself'),
      h('p', {}, 'Begin with an empty grid and tap the hits in. One bar can be copied to the others, and a section to the ones like it.'),
      button('Start with an empty grid', { onclick: () => { scratch = true; fill(body, h('p', { class: 'loading' }, 'Loading')); load(); } })));
    body.querySelector('h2').focus();
  }

  // moving between sections --------------------------------------------------------------
  function go(index) {
    const playing = player.playing;
    st.at = Math.min(st.model.sections.length - 1, Math.max(first(), index)); st.picked = null;
    player.stop(); player.loop = null;   // a selection belongs to the section it was made in
    if (playing) player.play(s()).then(waves); else player.stop();
    draw(); grid.start(); dialog.scrollTo(0, 0);
    if (!playing) prepare();
  }
  /** Fetch what this section needs while the person reads, so Play answers at once. */
  async function prepare() {
    const now = s();
    if (now.all && !st.waves.has(now.clips.ref)) say(h('p', {}, 'Getting the whole song ready. This takes a few seconds.'));
    try { if (await player.load(now)) { waves(); if (now.all) say(); } } catch (err) { say(problem(err)); }
  }
  function waves() {
    const got = player.original(); const v = s().clips.ref;
    if (got && v && player.section && player.section.clips.ref === v && !st.waves.has(v)) { st.waves.set(v, outlineOf(got, Math.max(12000, Math.round((got.duration || 0) * 100)))); if (open) grid.draw(); }
  }
  // One loop, however often it is started: a press on the picture restarts while it plays.
  function follow() { if (!open) return; const at = player.where(); grid.head(at); if (at !== null) frame = requestAnimationFrame(follow); }

  // changing -------------------------------------------------------------------------------
  function change(fn) {
    if (st.busy) return;
    fn(); keep();
    const p = st.picked;
    if (p) st.picked = st.model.hits(s(), { gone: true }).find((x) => x.key === p.key) || null;
    draw();
  }
  function keep() { if (st.model.dirty) ctx.drafts.set(draftKey(ref), st.model.snapshot()); else ctx.drafts.clear(draftKey(ref)); }
  function step(fn) { const parts = JSON.stringify(st.model.parts); change(() => { st.picked = null; fn(); }); if (JSON.stringify(st.model.parts) !== parts) preview(); }
  /** What the section settings make of the part. The server knows; nothing is saved. */
  async function preview() {
    const turn = st.looked += 1; const list = st.model.partList();
    try {
      const page = list.length ? await ctx.api(at('/preview'), { method: 'POST', json: { sections: list } }) : st.page;
      if (turn !== st.looked || !open) return;
      st.model.setPage(page, { preview: list.length > 0 });
      say();
    } catch (err) {
      if (turn !== st.looked) return;
      st.model.undo(); keep(); say(problem(err));
    }
    draw();
  }
  const setPart = (what) => { change(() => st.model.setPart(s(), what, others())); preview(); };

  function gridKey(name, hit) {
    if ((name === 'Delete' || name === 'Backspace') && hit) { remove(hit); return true; }
    if ((name === '+' || name === '=' || name === '-') && hit && hit.loud) {
      st.picked = hit; louder(hit, Math.min(127, Math.max(1, hit.loud + (name === '-' ? -8 : 8)))); return true;
    }
    return false;
  }
  const remove = (hit) => change(() => { st.model.set(home(hit), hit, 0, others(hit)); st.picked = null; });
  const louder = (hit, loud) => { player.tap(hit.drum, loud); change(() => st.model.set(home(hit), hit, loud, others(hit))); };
  function globalKey(event) {
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || !st.model) return;
    const name = event.key.toLowerCase();
    if ((event.ctrlKey || event.metaKey) && name === 'z') { event.preventDefault(); step(() => (event.shiftKey ? st.model.redo() : st.model.undo())); return; }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const fn = { p: play, l: () => loopOn(player.loop ? null : loopBar()), s: () => speed(SPEEDS[(SPEEDS.indexOf(player.speed) + 1) % SPEEDS.length]), o: () => side(st.side === 'original' ? 'new' : 'original'), b: () => toggle('band'), k: () => toggle('click'), '[': () => go(st.at - 1), ']': () => go(st.at + 1) }[name];
    if (fn) { event.preventDefault(); fn(); }
  }

  // playing --------------------------------------------------------------------------------
  /** The bar the cursor is in, to go round. */
  function loopBar() {
    const bar = s().bars.find((b) => b.bar === grid.bar()) || s().bars[0]; const from = Math.max(0, bar.start - s().start);
    return loopSpan(s(), from, bar.start - s().start + bar.beats * bar.beat_seconds);
  }
  /** From `part` of the way through the section; without one, start or stop. */
  function play(part) {
    if (part === undefined && player.playing) { player.stop(); return; }
    player.play(s(), part).then(waves).catch((err) => { player.stop(); say(problem(err)); });
  }
  function side(which) { if (which === 'original' && !can('ref')) return; st.side = which; tune(); }
  function toggle(name) { st[name] = !st[name]; tune(); }
  function loopOn(loop) {
    player.setLoop(loop); paintPlay(); grid.draw();
    // A new selection says what to copy, and where to: the Copy lists follow it.
    if (!loop || s().all) return;
    const pick = copyPick(s(), loop, songBars().map(([bar]) => bar));
    st.copy = pick.from; st.copyTo = pick.to; tools();
  }
  const speed = (value) => { player.setSpeed(value); paintPlay(); };
  /** "Looping bar 5 to bar 6, beat 3", in Reaper's numbers. */
  function looping() {
    const sec = (part) => part * s().duration;
    const name = (at, end) => {
      const bar = [...s().bars].reverse().find((b) => b.start - s().start <= at - (end ? 0.001 : -0.001)) || s().bars[0];
      const beat = Math.round((at - (bar.start - s().start)) / bar.beat_seconds) + (end ? 0 : 1);
      return `${ruler(bar.bar)}.${beat}`;
    };
    return `Looping ${name(sec(player.loop.from))} to the end of ${name(sec(player.loop.to), true)}`;
  }
  function tune() { player.set({ side: st.side, band: st.band, click: st.click, studio: st.studio && studioReady() }); paintPlay(); help(); }
  // With the studio kit's own drums under the grid there is nothing to wait for, so no switch.
  const studioReady = () => st.page.studio_kit && !st.model.dirty && !st.own;

  // drawing --------------------------------------------------------------------------------
  function draw() { if (!st.model || !open) return; if (st.studio && !studioReady()) { st.studio = false; } tune(); if (st.studioTool) st.studioTool.hidden = Boolean(st.own); nav(); same(); keeping(); grid.draw(); volumes.draw(drumsHere()); hitBox(); tools(); notes(); behind(); foot(); }
  const redraw = (el, ...what) => keepFocus(el, () => fill(el, ...what));

  function nav() {
    const all = st.model.sections; const done = all.filter((x) => x.done).length; const now = s();
    const old = box.nav.querySelector('ol')?.scrollLeft || 0;
    redraw(box.nav, h('div', { class: 'dr-where' },
      button('Previous', { class: 'small', disabled: st.at === first(), 'aria-label': 'Previous section', 'data-focus': 'prev', onclick: () => go(st.at - 1) }),
      h('div', {}, h('h2', {}, now.name), h('p', { class: 'quiet' }, `${now.all ? 'The whole song' : `${st.at + 1} of ${all.length}`}, bars ${ruler(now.bar)} to ${ruler(now.end_beat > 1 ? now.end_bar : now.end_bar - 1)}`)),
      button('Next', { class: 'small', disabled: st.at === all.length - 1, 'aria-label': 'Next section', 'data-focus': 'next', onclick: () => go(st.at + 1) })),
    h('ol', { class: 'dr-list', 'aria-label': `Sections, ${done} of ${all.length} checked` }, first() < 0 && h('li', {}, h('button', { type: 'button', 'aria-current': st.at < 0 ? 'true' : undefined, 'data-focus': 'sec-all', onclick: () => go(-1) }, 'All')),
      all.map((x, i) => h('li', {}, h('button', { type: 'button', class: x.done ? 'done' : '', 'aria-current': i === st.at ? 'true' : undefined, 'data-focus': `sec-${i}`, onclick: () => go(i) },
      x.done && h('span', { 'aria-hidden': 'true' }, '✓ '), x.name, x.done && h('span', { class: 'sr' }, ', checked'), st.model.changes(x) > 0 && h('span', { class: 'dr-dot' }, h('span', { class: 'sr' }, ', not saved')))))));
    const here = box.nav.querySelector('[aria-current]'); const list = box.nav.querySelector('ol');
    if (list) list.scrollLeft = old;
    if (here && list && st.shown !== st.at) { st.shown = st.at; list.scrollLeft = here.offsetLeft - list.clientWidth / 2 + here.offsetWidth / 2; }
  }

  function paintPlay() {
    if (!st.model) return;
    const pressed = (on) => ({ 'aria-pressed': on ? 'true' : 'false' });
    const bandSide = st.side === 'original' ? 'ref-band' : 'cand-band';
    const was = st.shownLoop; st.shownLoop = player.loop;
    redraw(box.play,
      button(player.playing ? 'Stop' : 'Play', { class: 'primary dr-go', 'data-focus': 'play', onclick: () => play() }),
      h('div', { class: 'seg', role: 'group', 'aria-label': 'What to listen to' },
        button('Original', { ...pressed(st.side === 'original'), disabled: !can('ref'), 'data-focus': 'side-o', onclick: () => side('original') }),
        button('New part', { ...pressed(st.side === 'new'), 'data-focus': 'side-n', onclick: () => side('new') })),
      button('Band', { class: 'toggle', ...pressed(st.band && can(bandSide)), disabled: !can(bandSide), 'data-focus': 'band', onclick: () => toggle('band') }),
      volumes.master,
      button('Click', { class: 'toggle', ...pressed(st.click && st.side === 'new'), disabled: st.side !== 'new', 'data-focus': 'click', onclick: () => toggle('click') }),
      studioReady() && button('Studio kit', { class: 'toggle', ...pressed(st.studio), 'data-focus': 'studio', onclick: async () => { st.studio = !st.studio; tune(); if (st.studio && player.playing) player.play(s()); else prepare(); } }),
      h('div', { class: 'seg', role: 'group', 'aria-label': 'Speed' }, SPEEDS.map((v) => button(`${v}%`, { ...pressed(player.speed === v), 'data-focus': `speed-${v}`, onclick: () => speed(v) }))),
      h('label', { class: 'dr-grid' }, 'Grid', gridPick()),
      h('div', { class: 'dr-zoom' }, button('−', { 'aria-label': 'Show more bars', 'data-focus': 'out', onclick: () => grid.zoom(-1) }), button('+', { 'aria-label': 'Bigger steps', 'data-focus': 'in', onclick: () => grid.zoom(1) })),
      player.loop && h('div', { class: 'dr-looping' }, h('span', { role: 'status' }, looping()), button('Play the whole section', { class: 'small', 'data-focus': 'unloop', onclick: () => loopOn(null) })));
  }
  function gridPick() {
    const own = st.page.subdivision;
    const offered = GRIDS.some(([n]) => n === own) ? GRIDS : [...GRIDS, [own, `${own} to a beat`]];
    const el = h('select', { 'data-focus': 'grid-step', onchange: () => { const n = Number(el.value); st.grid = n === own ? 0 : n; draw(); } },
      offered.map(([n, name]) => h('option', { value: n }, n === own ? `${name} (this song)` : name)));
    el.value = String(steps());
    return el;
  }
  function help() {
    const bandSide = st.side === 'original' ? 'ref-band' : 'cand-band'; const a = st.page.audio;
    const text = !can('ref') && !st.page.recording ? 'Tap the grid to add a hit. Tap a hit to change it or take it out.'
      : !can('ref') ? a.ref.why
        : st.side === 'original' ? 'Listen to what was played. The section goes round until you stop. Then switch to New part.'
          : `This is the part for the gig, on ${st.own ? 'the studio kit' : 'a stand-in kit'}. Listen for hits that are missing, too many, or on the wrong drum, and fix them on the grid. Drag a hit sideways to move it in time, or up and down to another drum.`;
    const why = !can(bandSide) && can('ref') ? a[bandSide].why : '';
    // How close the original, stretched onto the click, lands to the new part: measured by the
    // site when it lined the song up, said next to the switches it is about.
    const lined = can('ref') && onOneClock(s()) ? st.page.band?.lined_up || '' : '';
    const long = st.page.bars ? '' : st.page.start === 'recording' ? 'Nobody has said yet how long this song is, so the grid goes on to the last hit that was found. Fill in the bars under Song facts, and what comes after the end goes away.'
      : 'The site does not know yet how long this song is, so there are only a few bars here. Fill in the bars and the sections under Song facts first, or start here and go on later.';
    const sign = `${text}|${why}|${lined}|${long}|${st.credit}`;
    if (box.help.sign === sign) return;
    box.help.sign = sign;
    fill(box.help, h('p', {}, text), why && h('p', { class: 'quiet' }, why), lined && h('details', { class: 'dr-more' }, h('summary', {}, 'How well it lines up'), h('p', { class: 'quiet' }, lined)), long && h('p', { class: 'quiet' }, long),
      st.credit && h('p', { class: 'quiet' }, st.credit, ' ', !st.own && h('a', { href: 'https://creativecommons.org/licenses/by/4.0/', target: '_blank', rel: 'noopener' }, 'Licence')));
  }
  function same() {
    const twins = st.model.twins(s()); const more = st.show ? 0 : drumsHere('song').length - drumsHere().length;
    redraw(grid.all, h('div', { class: 'buttons' },
      (more > 0 || st.show) && button(st.show ? 'Only the drums of this section' : `Show ${plural(more, 'more drum')}`, { class: 'small', 'data-focus': 'all', onclick: () => showRows(st.show ? '' : 'song') }),
      st.show !== 'kit' && button('Show the whole kit', { class: 'small', 'data-focus': 'kit', onclick: () => showRows('kit') })));
    const named = s().all && st.model.sections.some((x) => st.model.twins(x).length);
    redraw(box.same, (twins.length > 0 || named) && h('label', { class: 'dr-check' }, h('input', { type: 'checkbox', checked: st.together, 'data-focus': 'together', onchange: (e) => { st.together = e.currentTarget.checked; } }),
      h('span', {}, named ? 'Change the other parts with the same name too. ' : `Change the other ${twins.length === 1 ? 'part' : `${twins.length} parts`} called “${s().name}” too. `, h('span', { class: 'quiet' }, 'Sections with the same name are meant to be the same.'))));
  }
  function hitBox() {
    const x = st.picked;
    if (!x) { redraw(box.hit); return; }
    const where = `bar ${ruler(x.bar)}, ${sayBeat(x.beat, steps())}`; const fixed = !st.page.instruments.includes(x.drum);
    const gone = x.state === 'gone';
    redraw(box.hit, h('div', { class: 'dr-hit-head' }, h('strong', {}, drumName(x.drum)), h('span', {}, `${where}: ${gone ? 'taken out' : `${loudness(x.loud)} (${x.loud})`}`), button('Done', { class: 'small', 'data-focus': 'hit-done', onclick: () => { st.picked = null; draw(); grid.focus(); } })),
      fixed ? h('p', { class: 'quiet' }, 'The site has no name for this note, so it stays as it is.')
        : gone ? h('div', { class: 'buttons' }, button('Put it back', { 'data-focus': 'hit-main', onclick: () => { player.tap(x.drum, x.was); change(() => st.model.set(home(x), x, x.was, others(x))); } }))
          : h('div', { class: 'dr-hit-tools' }, button('Take it out', { 'data-focus': 'hit-main', onclick: () => remove(x) }),
            select('Change to', DRUMS.filter(([d]) => st.page.instruments.includes(d)), x.drum, (to) => { player.tap(to, st.model.usual(to)); change(() => { st.model.swap(home(x), x, to, others(x)); st.picked = st.model.hits(s()).find((y) => y.bar === x.bar && y.beat === x.beat && y.drum === to) || null; }); }, { 'data-focus': 'hit-to' }),
            h('div', { class: 'seg', role: 'group', 'aria-label': 'How loud' }, LEVELS.map(([word, loud], i) => button(word, { 'data-focus': `loud-${i}`, 'aria-pressed': LEVELS.reduce((a, b) => (Math.abs(b[1] - x.loud) < Math.abs(a[1] - x.loud) ? b : a))[1] === loud ? 'true' : 'false', onclick: () => louder(x, loud) })))));
  }

  function tools() {
    const now = s(); box.tools.hidden = Boolean(now.all);
    if (now.all) return;
    const part = st.model.part(now); const bars = now.bars.map((b) => b.bar); const here = grid.bar() || bars[0];
    const names = inOrder(new Set(st.model.hits(now).map((x) => x.drum))).filter((d) => st.page.instruments.includes(d));
    const list = Object.entries(part.voicing || {}); const from = names.includes(st.from) ? st.from : names[0];
    const mask = part.hats && !HATS.some(([v]) => v === part.hats);
    if (!box.tools.childNodes.length) {
      box.detail = h('details', { class: 'dr-more' }, h('summary', {}, 'Copy bars, and how this section is played'), box.inside = h('div', { class: 'dr-inside' }));
      fill(box.tools, box.detail);
    }
    redraw(box.inside,
      h('div', { class: 'dr-tool' }, h('h3', {}, 'Copy'), h('p', { class: 'quiet' }, 'What was in the other place goes away.'),
        select(`Bar`, bars.map((b) => [String(b), String(ruler(b))]), String(st.copy && bars.includes(st.copy) ? st.copy : here), (v) => { st.copy = Number(v); tools(); }, { 'data-focus': 'copy-from' }),
        h('div', { class: 'buttons' },
          button('To the next bar', { 'data-focus': 'copy-1', onclick: () => copyBar((b, i) => i === 1) }), button('To the next 3', { 'data-focus': 'copy-3', onclick: () => copyBar((b, i) => i > 0 && i < 4) }), button('To the whole section', { 'data-focus': 'copy-all', onclick: () => copyBar(() => true) })),
        h('div', { class: 'dr-pair' },
          select('Or to any bar of the song', [['', 'Choose a bar'], ...songBars().map(([bar, names]) => [String(bar), `${ruler(bar)}, ${names.join(' and ')}`])], String(st.copyTo || ''), (v) => { st.copyTo = Number(v); }, { 'data-focus': 'copy-to' }),
          button('Copy there', { 'data-focus': 'copy-there', onclick: copyThere })),
        st.page.start === 'recording' && button('Put this bar back as it was played', { 'data-focus': 'as-played', onclick: (e) => playedBar(e.currentTarget) }),
        now.marked && st.model.sections.length > 1 && button('Copy this section to others', { 'data-focus': 'copy-sec', onclick: copySection })),
      h('div', { class: 'dr-tool' }, h('h3', {}, 'Drums'),
        st.show !== 'kit' && select('Add a row for', [['', 'Choose a drum'], ...DRUMS.filter(([d]) => st.page.instruments.includes(d) && !drumsHere().includes(d))], '', (d) => { if (d) { st.extra.add(d); player.tap(d, 96); draw(); } }, { 'data-focus': 'row-add' }),
        now.marked && names.length > 0 && h('div', { class: 'dr-pair' }, select('Play every', names.map((d) => [d, drumName(d)]), from, (d) => { st.from = d; }, { 'data-focus': 'voice-from' }),
          select('on', [['', 'Choose a drum'], ...DRUMS.filter(([d]) => st.page.instruments.includes(d))], '', (to) => { const d = st.from && names.includes(st.from) ? st.from : from; if (to && to !== d) setPart({ voicing: { ...part.voicing, [d]: to } }); }, { 'data-focus': 'voice-to' })),
        list.map(([a, b]) => h('p', { class: 'dr-line' }, `Every ${drumName(a).toLowerCase()} is played on ${drumName(b).toLowerCase()}. `, button('Undo this', { class: 'small', onclick: () => { const { [a]: _, ...rest } = part.voicing; setPart({ voicing: rest }); } })))),
      now.marked && h('div', { class: 'dr-tool' }, h('h3', {}, 'The whole section'),
        select('Closed hi-hat', [...HATS.filter(([v]) => v !== 'shuffle' || st.page.subdivision % 3 === 0), ...(mask ? [[part.hats, `Pattern ${part.hats}`]] : [])], part.hats || '', (v) => setPart({ hats: v }), { 'data-focus': 'hats' }),
        h('p', { class: 'quiet' }, 'This fills the holes in a steady hi-hat. Hits that are there stay as they are.'),
        (st.page.can_backbeat || part.backbeat) && select('Snare on 2 and 4', [['', 'As it was heard'], ['sidestick', 'Side-stick'], ['snare', 'Snare']], part.backbeat || '', (v) => setPart({ backbeat: v }), { 'data-focus': 'backbeat' }),
        button('Empty this section', { 'data-focus': 'empty', onclick: () => change(() => { st.model.empty(now, others()); st.picked = null; }) })));
  }
  function copyBar(which) {
    const now = s(); const bars = now.bars.map((b) => b.bar); const from = st.copy && bars.includes(st.copy) ? st.copy : grid.bar() || bars[0];
    const to = bars.filter((b) => which(b, b - from));
    change(() => { st.model.copyBar(now, from, to, others()); st.picked = null; });
    say(h('p', {}, to.filter((b) => b !== from).length ? `Bar ${ruler(from)} is copied. Undo takes it back.` : `Bar ${ruler(from)} is the last one of this section.`));
  }
  /** Every bar of the song with the sections it is in: [[bar, [name ...]] ...]. */
  function songBars() {
    const all = new Map();
    for (const x of st.model.sections) for (const b of x.bars) all.set(b.bar, [...(all.get(b.bar) || []), x.name]);
    return [...all].sort((a, b) => a[0] - b[0]);
  }
  function copyThere() {
    // The bar the list says, not where the cursor has gone to since it was drawn.
    const from = Number(box.inside.querySelector('[data-focus="copy-from"]').value); const to = st.copyTo;
    if (!to) { say(h('p', {}, 'Choose the bar to copy to first.')); return; }
    if (to === from) { say(h('p', {}, `That is bar ${ruler(from)} itself.`)); return; }
    let got; change(() => { got = st.model.copyBarTo(from, to, { together: st.together }); st.picked = null; });
    if (!got) return;
    const also = [...new Set(got.also.map((x) => x.name))];
    say(h('p', {}, `Bar ${ruler(from)} is copied to bar ${ruler(to)}${also.length ? `, and to the other parts called “${also.join('” and “')}”` : ''}. Undo takes it back.`));
  }
  function copySection() {
    const now = s(); const all = st.model.sections.filter((x) => x.marked && x !== now); const twins = st.model.twins(now);
    const boxes = all.map((x) => h('input', { type: 'checkbox', checked: twins.includes(x) }));
    const ask = h('dialog', { class: 'dialog', 'aria-labelledby': 'copy-title' }, h('h2', { id: 'copy-title' }, `Copy “${now.name}” to`),
      h('p', {}, twins.length ? 'Sections with the same name are ticked: they are meant to be the same part.' : 'They get the same hits, as far as they are long. What was there goes away.'),
      h('div', { class: 'dr-ticks' }, all.map((x, i) => h('label', { class: 'dr-check' }, boxes[i], `${x.name}, bar ${ruler(x.bar)}`))),
      h('div', { class: 'buttons' }, button('Copy', { class: 'primary', onclick: () => ask.close('yes') }), button('Cancel', { onclick: () => ask.close('') })));
    ask.addEventListener('close', () => {
      const to = all.filter((_, i) => boxes[i].checked); ask.remove();
      if (ask.returnValue !== 'yes' || !to.length) return;
      change(() => st.model.copySection(now, to)); say(h('p', {}, `Copied to ${plural(to.length, 'section')}. Undo takes it back.`));
    });
    ask.addEventListener('cancel', (e) => e.stopPropagation()); ask.addEventListener('keydown', (e) => e.stopPropagation());
    dialog.append(ask); ask.showModal();
  }

  // bars held as they are --------------------------------------------------------------------
  function keeping() {
    if (st.page.start !== 'recording' || s().all) { fill(box.keep); return; }
    redraw(box.keep, h('div', { class: 'dr-keepbars', role: 'group', 'aria-label': 'Bars kept as they are' },
      h('span', {}, 'Keep as it is'),
      s().bars.map(keepButton)),
    h('p', { class: 'quiet' }, 'Switch on a bar that is right. It stays as you see it: evening out the sections leaves it alone, and only your own corrections change it.'));
  }
  function keepButton(b) {
    const ask = keeps.wanted(b.bar); const on = ask ? ask.keep : Boolean(b.keep); const name = ruler(b.bar);
    return h('button', { type: 'button', class: 'btn small toggle', 'aria-pressed': String(on), 'aria-busy': ask ? 'true' : undefined, 'data-focus': `keep-${b.bar}`,
      title: ask ? `Saving bar ${name}` : on ? `Bar ${name} is kept as it is` : `Keep bar ${name} exactly as it is now`,
      onclick: () => { slot.replaceChildren(); keeps.ask(b.bar, !on); } }, String(name), ask && h('span', { class: 'sr' }, ', saving'));
  }
  const keeps = keepQueue({
    send: async (bar, { keep, asPlayed }) => took(await ctx.api(at('/keep'), { method: 'PUT', json: { base_version: st.page.version, bar, keep, as_played: asPlayed } })),
    kept: (bar) => Boolean(st.page.sections.flatMap((x) => x.bars).find((b) => b.bar === bar)?.keep),
    changed: () => draw(),
    // Once for the whole line, not once a bar.
    over: (saved) => { if (saved) making(); draw(); },
    failed: (err, bars) => {
      const which = `${bars.length === 1 ? 'Bar' : 'Bars'} ${bars.map(ruler).join(', ')} ${bars.length === 1 ? 'was' : 'were'} not saved.`;
      if (open) slot.replaceChildren(problem(err, { onReload: () => { slot.replaceChildren(); load(); }, kept: which }), err.conflict ? '' : h('p', {}, which));
      else toast(which);
    },
  });
  // Leaving the site with bars still in line would lose them.
  const unsent = (event) => { if (keeps.size) event.preventDefault(); };
  addEventListener('beforeunload', unsent);
  /** The bar as the drummer played it, fills and all: what evening out may have taken. */
  async function playedBar(button) {
    const bar = Number(box.inside.querySelector('[data-focus="copy-from"]').value);
    await act(button, slot, async () => {
      if (await keeps.ask(bar, true, true)) say(h('p', {}, `Bar ${ruler(bar)} is as it was played, with your corrections on top. Switch it off under “Keep as it is” to undo that.`));
    });
  }

  // notes --------------------------------------------------------------------------------
  function notes() {
    const here = st.page.notes.filter((n) => n.phase === undefined || n.phase === 'drums').filter((n) => st.model.inSection(s(), n.bar, n.beat || 1));
    const waiting = here.filter((n) => n.status === 'open'); const past = here.filter((n) => n.status !== 'open');
    if (!box.notes.childNodes.length) {
      const text = h('textarea', { rows: 2, maxlength: 500, id: 'dr-note', 'aria-label': 'What you heard', value: ctx.drafts.get(noteKey(ref)) || '', oninput: () => (text.value ? ctx.drafts.set(noteKey(ref), text.value) : ctx.drafts.clear(noteKey(ref))) });
      const wrong = h('div', { class: 'slot' });
      const send = button('Write it down', { onclick: () => act(send, wrong, async () => {
        const got = await ctx.api(`${base}/notes`, { method: 'POST', json: { kind: 'other', bar: grid.bar() || s().bar, beat: grid.beat() || s().beat, comment: text.value } });
        text.value = ''; ctx.drafts.clear(noteKey(ref)); st.page.notes = got.notes; notes();
      }) });
      box.wait = h('div'); box.past = h('div'); box.count = h('summary', {});
      fill(box.notes, box.wait, h('details', { class: 'dr-more', open: Boolean(text.value) }, h('summary', {}, 'Not sure? Leave a note for the others'), h('div', { class: 'dr-inside' }, h('p', { class: 'quiet' }, 'The note goes where the dotted frame on the grid is. It changes nothing in the part.'), text, send, wrong)),
        box.log = h('details', { class: 'dr-more' }, box.count, box.past));
    }
    const line = (n) => {
      const wrong = h('div', { class: 'slot' });
      const what = `${WHAT[n.kind] || n.kind}${n.instrument ? `: ${drumName(n.instrument).toLowerCase()}` : ''}${n.swap_to ? ` to ${drumName(n.swap_to).toLowerCase()}` : ''}`;
      const doing = (word, action) => { const b = button(word, { class: 'small', onclick: () => act(b, wrong, () => noteAct(n, action), { onReload: () => load() }) }); return b; };
      const known = ['missing-hit', 'extra-hit', 'swap-hit'].includes(n.kind);
      return h('li', {}, h('p', {}, h('strong', {}, `Bar ${ruler(n.bar)}, ${sayBeat(n.beat || 1, st.page.subdivision)}. `), what), n.comment && !/^(from the grid|promoted)/.test(n.comment) && h('p', { class: 'said' }, n.comment),
        h('div', { class: 'buttons' }, n.status === 'open' && known && doing('Do it', 'promote'), n.status === 'open' && doing('It is fine as it is', 'dismiss'),
          n.status === 'promoted' && doing('Take it back', 'demote'), n.status === 'dismissed' && doing('Open it again', 'reopen'), n.status !== 'promoted' && doing('Delete the note', 'remove')), wrong);
    };
    fill(box.wait, waiting.length > 0 && h('div', { class: 'dr-waiting' }, h('h3', {}, `${plural(waiting.length, 'note')} to decide here`), h('ul', { class: 'plain-list' }, waiting.map(line))));
    box.log.hidden = !past.length;
    box.count.textContent = `What was decided here before (${past.length})`;
    fill(box.past, h('ul', { class: 'plain-list dr-past' }, past.map(line)));
  }
  const noteAct = (n, action) => inTurn(() => decide(n, action));
  async function decide(n, action) {
    const part = action === 'promote' || action === 'demote';
    const got = await ctx.api(at('/notes/act'), { method: 'POST', json: { key: n.key, action, ...(part ? { base_version: st.page.version } : {}) } });
    if (part) { await took(got); making(); } else st.page.notes = got.notes;
    draw();
  }

  // saving -------------------------------------------------------------------------------
  function foot() {
    const n = st.model.changes(); const now = s(); const last = st.model.sections.every((x) => x === now || x.done);
    const sure = `${n ? 'Save, section' : 'Section'} is right${last || now.done ? '' : ', next'}`;
    redraw(box.foot, st.notice, h('p', { class: 'dr-count' }, keeps.size ? 'Saving the bars to keep.' : n ? '' : !st.model.base.size ? 'Nothing here yet.' : st.page.rebuild ? (st.making ? 'Everything is saved. The MIDI file is being made.' : 'Everything is saved. The MIDI file is not made from it yet: see “The whole part”.') : 'Everything is saved.'),
      h('div', { class: 'buttons' },
        st.model.past.length + st.model.future.length > 0 && [button('Undo', { 'data-focus': 'undo', disabled: !st.model.past.length, onclick: () => step(() => st.model.undo()) }), button('Redo', { 'data-focus': 'redo', disabled: !st.model.future.length, onclick: () => step(() => st.model.redo()) })],
        n > 0 && button(`Save ${plural(n, 'change')}`, { 'data-focus': 'save', onclick: (e) => act(e.currentTarget, slot, save, { kept: '' }) }),
        now.all || (!n && !st.model.base.size) ? null : now.done && !n ? button('Listen to this section again', { 'data-focus': 'done', onclick: (e) => act(e.currentTarget, slot, () => tick(false)) })
          : button(sure, { class: 'primary', 'data-focus': 'done', onclick: (e) => act(e.currentTarget, slot, () => tick(true)) })));
  }
  /** The server's answer to a change: the part as it is now. */
  async function took(page) {
    st.page = page; st.model.setPage(page);
    if (Object.keys(st.model.parts).length) await preview();
  }
  async function save() {
    if (!st.model.dirty) return true;
    st.busy = true; st.notice = null;
    return inTurn(send);
  }
  async function send() {
    try {
      const edits = st.model.edits(); let sections = st.model.partList();
      do {
        const page = await ctx.api(at('/edits'), { method: 'PUT', json: { base_version: st.page.version, edits: edits.splice(0, BATCH), sections } });
        sections = []; st.page = page; st.model.setPage(page); keep();
      } while (edits.length);
      st.model.over = {}; st.model.swaps = {}; st.model.parts = {}; st.model.past = []; st.model.future = []; st.picked = null; scratch = false;
      keep(); making(); say(h('p', {}, 'Saved.'));
      return true;
    } catch (err) {
      if (!err.conflict) throw err;
      // Somebody was first. Theirs is the ground now and these changes stay on top of it.
      const page = await ctx.api(at());
      st.page = page; st.model.setPage(page);
      if (Object.keys(st.model.parts).length) await preview();
      keep();
      st.notice = h('p', { class: 'notice bad', role: 'alert' }, `${err.author ? person(err.author) : 'Somebody'} saved this song while you were working. `, st.model.dirty ? 'Your changes are still here, on top of theirs. Listen once more, then save.' : 'All your changes were in theirs already.');
      return false;
    } finally { st.busy = false; draw(); }
  }
  async function tick(done) {
    const now = s();
    if (done && !await save()) return;
    const got = await ctx.api(`${base}/done`, { method: 'PUT', json: { bar: now.bar, beat: now.beat, done } });
    st.page.notes = got.notes;
    const is = (x) => got.done.some(([bar, beat]) => bar === x.bar && Math.abs(beat - x.beat) < 0.001);
    for (const list of [st.page.sections, st.model.sections]) for (const x of list) x.done = is(x);
    const all = st.model.sections; const next = [...all.keys()].map((i) => (st.at + 1 + i) % all.length).find((i) => !all[i].done);
    if (!done) { draw(); return; }
    if (next === undefined) { say(h('p', {}, 'Every section is checked. Close this, listen to the whole part once, and mark it as done.')); draw(); return; }
    say(h('p', {}, `${now.name} is checked.`)); if (st.side === 'new' && can('ref') && !player.playing) st.side = 'original';
    go(next);
  }

  // the MIDI file, and what else is about the whole part --------------------------------------
  function whole() {
    const params = async () => {
      if (!st.page.by_hand) return {};
      const yes = await confirmDialog({ title: 'Replace the drum part?', text: `${st.page.by_hand} Making it again from what the site knows leaves that out. The file as it is now stays in the history of the song.`, yes: 'Replace it' });
      return yes ? { replace: true } : null;
    };
    st.make = jobWidget({ ref, kind: 'drums_rebuild', ctx, label: 'Make the MIDI file', again: 'Make the MIDI file', params, primary: false, onDone: () => load({ fresh: true }) });
    const even = st.page.can_even_out && jobWidget({ ref, kind: 'drums_rebuild', ctx, label: 'Even out the sections', again: 'Even out the sections', primary: false, onDone: () => load({ fresh: true }),
      params: async () => (await keeps.idle()) && (await confirmDialog({ title: 'Even out the sections?', text: 'In each section the bars that repeat become the same, and hits that are only in one of them go. That cleans up most mistakes, and it takes out fills too: switch on “Keep as it is” for those first. Your saved changes stay. Sections with the same name become one part.', yes: 'Even them out' }) ? { even_out: true, ...(st.page.by_hand ? { replace: true } : {}) } : null) });
    const kit = jobWidget({ ref, kind: 'drums_render', ctx, label: 'Play it on the studio kit', again: 'Play it on the studio kit again', primary: false, onDone: () => load({ fresh: true }) });
    st.jobs.push(st.make, kit); if (even) st.jobs.push(even);
    fill(box.whole, h('details', { class: 'dr-more', open: st.page.rebuild || undefined }, h('summary', {}, 'The whole part'), h('div', { class: 'dr-inside' },
      h('div', { class: 'dr-tool' }, h('h3', {}, 'MIDI file for Reaper'), h('p', { class: 'quiet' }, 'It is made again each time you save.'), st.make.el),
      even && h('div', { class: 'dr-tool' }, h('h3', {}, 'Repeated bars'), h('p', { class: 'quiet' }, 'Best done once, when all sections are marked and the fills are ticked to keep.'), even.el),
      st.studioTool = h('div', { class: 'dr-tool', hidden: st.own }, h('h3', {}, 'Studio kit'), h('p', { class: 'quiet' }, "The kit here is a simple one, for finding mistakes. Paolo's computer records the part on the real one after each change; then there is a Studio kit switch next to Play."), kit.el))),
    h('p', { class: 'quiet dr-keys' }, 'On a keyboard: P plays, O changes between original and new part, B is the band, K the click, [ and ] change section, Ctrl+Z undoes. Over the grid, Ctrl and the wheel zoom, Alt and the wheel slide along.'));
  }
  /** What the part rests on moved, in a way making the file again does not put right. */
  function behind() {
    const { take_behind: take, not_evened: uneven } = st.page; const said = bandNotice(st.page);
    const sign = `${take}|${uneven}|${said && said.kind}|${said && said.why}`;
    if (box.behind.sign === sign) return;
    box.behind.sign = sign;
    if (take && !st.again) {
      st.again = jobWidget({ ref, kind: 'drums_transcribe', ctx, label: 'Write out the drums again', again: 'Write out the drums again', primary: false, onDone: () => load({ fresh: true }) });
      st.jobs.push(st.again);
    }
    // The band under the new part: lined up by the site itself when it can be, so this mostly
    // shows it happening; the button is for what has to come first, or a try that failed.
    if (said?.kind && st.bandJob?.kind !== said.kind) {
      st.bandJob = { kind: said.kind, ...jobWidget({ ref, kind: said.kind, ctx, params: said.params, label: BAND_JOB[said.kind] || 'Make it', again: BAND_JOB[said.kind] || 'Make it again', primary: false, onDone: () => load({ fresh: true }) }) };
      st.jobs.push(st.bandJob);
    }
    fill(box.behind, uneven && h('p', { class: 'notice' }, uneven),
      take && h('div', { class: 'notice' }, h('p', {}, 'The tempo was changed after the drums were written out from the recording. The hits are where they were played, but the bars have moved under them, so many may be on the wrong step.'),
        h('p', {}, 'Write them out again at the new tempo. What you corrected on the grid stays in the song.'), st.again.el),
      said && h('div', { class: 'notice' }, h('p', {}, said.why), said.kind && st.bandJob.el));
  }
  function making() { if (!st.page.rebuild) return; if (st.page.by_hand) return; st.making = true; st.make.start().then((ok) => { if (!ok) { st.making = false; foot(); } }); }

  load();
  return open;
}
