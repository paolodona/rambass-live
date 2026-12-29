// The lyrics of a song, from pasted words to timed lines, in one screen over the song page.
// Two ways to look at the same lines, Lines and Watch, and two more for who wants to time them by
// hand: tapping along, and moving them on the picture of the sound. What is done here is kept on
// this device all the time (ctx.drafts) and reaches the band only with Save.
import { h, fill, keepFocus } from '../lib/dom.js';
import { pitchSwitch } from '../lib/pitch.js';
import { act, button, confirmDialog, problem, toast } from '../lib/ui.js';
import { plural } from '../lib/state.js';
import { songPath } from '../api.js';
import { markedBar1 } from '../lib/clock.js';
import * as m from './lyrics-model.js';
import { choices, defaultSound, sound } from './lyrics-sound.js';
import { soundPanel, soundLine } from './lyrics-soundpanel.js';
import { lyricList } from './lyrics-list.js';
import { wordsPane } from './lyrics-words.js';
import { tapPane } from './lyrics-tap.js';
import { adjustPane } from './lyrics-adjust.js';
import { watchPane } from './lyrics-watch.js';

const MODES = [['words', 'Lines', wordsPane], ['watch', 'Watch', watchPane], ['tap', 'Tap the times', tapPane], ['adjust', 'Move on the picture', adjustPane]];
const MAIN = ['words', 'watch'];
const DEVICE = 'lyrics.device';
export const draftKey = (ref) => `${ref}.lyrics`;
const soundKey = (ref) => `${ref}.lyrics.sound`;

/** Where to begin: what is there decides. */
export function firstMode(cues) {
  return cues.some((c) => c.start === null) ? 'tap' : 'words';
}

/** What saving means for these lines: what to send, or why not yet. */
export function savePlan(cues, data) {
  const holes = m.holes(cues); const timed = m.toServer(cues); const left = m.waiting(cues);
  if (holes.length) return { stop: 'holes', holes };
  if (!timed.length && !left) return { stop: 'empty' };
  if (!timed.length && data.version && !data.broken) return { stop: 'untimed' };
  const text = m.toWords(cues);
  // The plain words are only for what has no time yet, or to say that nothing is left.
  const words = left > 0 || data.waiting.length > 0 ? text : null;
  return { cues: timed.length ? timed : null, words, left };
}

/** What the lines were timed on, as one text to compare: a count-in or bar 1 that was put right is
 *  worth saving also when no line moved. '' when nobody knows, which is nothing to save. */
export function timingOf(on) {
  const near = (x) => (typeof x === 'number' ? Math.round(x * 1000) : null);
  return on ? JSON.stringify([on.path, near(on.bar1), near(on.count_in)]) : '';
}

export async function openLyrics(song, ctx, { mode: asked, onClose } = {}) {
  const { drafts } = ctx; const { ref } = song; const path = songPath(ref);
  const said = h('p', { class: 'ly-said', role: 'status' });
  const saveSlot = h('div', { class: 'slot' });
  const save = button('Save', { class: 'primary', 'data-focus': 'ly-save', onclick: () => act(save, saveSlot, store) });
  const close = button('Close', { 'data-focus': 'ly-close', onclick: leave });
  const notes = h('div', { class: 'ly-notes' });
  const tabs = h('div', { class: 'ly-tabs', role: 'group', 'aria-label': 'What to do' });
  const pane = h('section', { class: 'ly-pane' });
  const body = h('div', { class: 'ly-body' }, h('p', { class: 'loading' }, 'Opening the lyrics'));
  const el = h('dialog', { class: 'ly', 'aria-labelledby': 'ly-title' },
    h('header', { class: 'ly-top' }, h('h2', { id: 'ly-title', tabindex: -1 }, song.title), said, pitchSwitch(song), close, save), saveSlot, notes, tabs, body);
  el.addEventListener('cancel', (event) => { event.preventDefault(); leave(); });
  document.body.append(el);
  el.showModal();
  el.querySelector('h2').focus();
  // Back on a phone closes this instead of leaving the song.
  history.pushState({ lyrics: ref }, '');
  window.addEventListener('popstate', gone);
  window.addEventListener('pagehide', keep);

  const device = { lag: 0, rate: 1, hold: false, ...drafts.get(DEVICE) };
  let data = null; let base = null; let wordsBase = null; let saved = ''; let savedOn = ''; let timedOn = null; let newer = null;
  let doc = m.undoable([]); let mode = 'words'; let view = null; let problems = new Map(); let chosen = null;
  let keeping = 0; let checking = 0; let frame = 0; let open = true; let showSound = false; let more = false; let until = null;
  const sounds = choices(song); const own = { ...drafts.get(soundKey(ref)) };
  const marked = markedBar1(drafts.get(`${ref}.byear`));

  const snd = sound(ref, { onChange: () => { paintTransport(); view?.moved?.(); run(); }, say: (what) => fill(app.soundSaid, what) });
  snd.lag = device.lag; snd.rate = device.rate;

  /** What the panes and the list work with. */
  const app = {
    song, ctx, snd, sounds, device, el, soundSaid: h('div', { class: 'ly-sound-said', role: 'status' }), cursor: 0,
    get data() { return data; }, get cues() { return doc.now; }, get mode() { return mode; }, get chosen() { return chosen; }, get timedOn() { return timedOn; },
    get problems() { return problems; }, get canUndo() { return doc.canUndo; },
    say, go: setMode, note, draw,
    index: (id) => doc.now.findIndex((c) => c.id === id),
    change(next, key = null) { if (doc.set(next, key)) changed(); },
    settle: () => doc.settle(),
    undo() { if (doc.undo()) changed(); }, redo() { if (doc.redo()) changed(); },
    choose(id, { from = '' } = {}) { chosen = id; list.paint(); view?.chose?.(id, from); },
    replace(cues, { from = null } = {}) { app.cursor = 0; chosen = null; if (from !== undefined) timedOn = from; app.change(cues); },
    edit: (id, caret) => list.edit(id, caret),
    /** The words as they were heard, on the clock of the lines. */
    get heard() {
      const { toShow } = m.clockMap(app.pairs({ clock: 'recording' }));
      return (data.heard || []).map(([start, end, text]) => ({ text, start: Math.round(toShow(start) * 1000), end: Math.round(toShow(end) * 1000) }));
    },
    /** A moment around `ms`, to hear whether a line starts in the right place. */
    hear(ms) { if (!snd.item) return; const at = ms / 1000; until = at + 1.4; snd.play(Math.max(snd.start(), at - 0.8)); },
    keepDevice() { drafts.set(DEVICE, device); snd.lag = device.lag; snd.rate = device.rate; },
    // the clocks
    isMeasured: () => data.recording.how === 'measured',
    bar1: () => own.bar1 ?? (data.recording.how === 'guess' ? marked : undefined) ?? data.recording.pairs[0][0],
    pairs(item) {
      if (item?.clock !== 'recording') return [[0, data.count_in]];
      return app.isMeasured() ? data.recording.pairs : [[app.bar1(), data.count_in]];
    },
    listen(item) {
      own.path = item.path; drafts.set(soundKey(ref), own);
      snd.choose(item, app.pairs(item)); view?.heard?.(); drawFooter();
    },
    setBar1(at, move) {
      const by = Math.round((app.bar1() - at) * 1000);
      own.bar1 = at; drafts.set(soundKey(ref), own);
      if (timedOn && typeof timedOn.bar1 === 'number') { timedOn = { ...timedOn, bar1: at }; keep(); paintSaved(); }
      if (move) app.change(m.shiftFrom(doc.now, 0, by));
      snd.choose(snd.item, app.pairs(snd.item)); view?.heard?.(); drawFooter();
    },
    /** These lines are being timed to what is playing now. */
    timing() {
      const { item } = snd;
      timedOn = { path: item.path, bar1: item.clock === 'recording' && !app.isMeasured() ? app.bar1() : null, count_in: data.count_in };
    },
    reload: load,
    async start(cues, options) {
      if (doc.now.some((c) => c.text.trim()) && !await confirmDialog({ title: 'Replace the lines that are here?', text: 'You can still take this back with Undo until you close.', yes: 'Replace them' })) return false;
      app.replace(cues, options); return true;
    },
  };
  const list = lyricList(app);

  // ── opening ────────────────────────────────────────────────────────────
  async function load() {
    try {
      const next = await ctx.api(`${path}/lyrics`);
      if (!open) return;
      take(next, true);
    } catch (err) {
      if (open) fill(body, problem(err), button('Try again', { class: 'primary', onclick: load }));
    }
  }
  const linesOf = (d) => [...m.fromServer(d.cues), ...d.waiting.map((text) => m.line(text))];
  function take(next, first = false) {
    data = next; base = next.version; wordsBase = next.words.version; timedOn = next.timed_on; newer = null;
    const lines = linesOf(next); saved = m.print(lines); savedOn = timingOf(next.timed_on);
    const draft = first ? drafts.get(draftKey(ref)) : null;
    if (draft && Array.isArray(draft.cues) && (m.print(draft.cues) !== saved || otherTiming(draft.timedOn))) {
      doc = m.undoable(m.revive(draft.cues)); timedOn = draft.timedOn ?? timedOn;
      if (draft.base !== base || draft.wordsBase !== wordsBase) { newer = { data: next, author: '' }; base = draft.base; wordsBase = draft.wordsBase; }
      else say('This is what you had not saved yet.');
    } else { doc = m.undoable(lines); if (draft) drafts.clear(draftKey(ref)); }
    app.cursor = m.dueAt(doc.now, Infinity); chosen = null;
    const item = sounds.find((s) => s.path === own.path) || defaultSound(song, sounds);
    if (item) snd.choose(item, app.pairs(item));
    if (first && next.problems) mapProblems(next.problems, m.closed(doc.now).filter((c) => c.start !== null));
    fill(body, list.el, pane, footer);
    drawFooter();
    setMode(asked || mode === 'words' ? asked || firstMode(doc.now) : mode);
    asked = null;
    changed(false);
  }

  // ── what is on the screen ──────────────────────────────────────────────
  function setMode(next) {
    if (!MODES.some(([key]) => key === next)) return;
    view?.stop?.(); snd.loop = null; mode = next; doc.settle();
    el.dataset.mode = mode;
    drawTabs();
    view = MODES.find(([key]) => key === mode)[2](app);
    fill(pane, view.el);
    pane.setAttribute('aria-label', MODES.find(([key]) => key === mode)[1]);
    list.paint(); view.draw?.(); view.moved?.();
    list.show(mode === 'tap' ? app.cursor : app.index(chosen));
  }
  function drawTabs() {
    keepFocus(tabs, () => fill(tabs,
      MODES.filter(([key]) => MAIN.includes(key) || more || key === mode).map(([key, label]) => button(label, { class: 'ly-tab', 'aria-pressed': key === mode ? 'true' : 'false',
        'data-focus': `ly-${key}`, onclick: () => setMode(key) })),
      button(more ? 'Less' : 'More', { class: 'ly-tab ly-more', 'data-focus': 'ly-more', 'aria-expanded': String(more), onclick: () => { more = !more; drawTabs(); } })));
  }
  function draw() { list.paint(); view?.draw?.(); paintSaved(); }
  function changed(mine = true) {
    if (chosen !== null && app.index(chosen) < 0) chosen = null;
    app.cursor = Math.min(app.cursor, doc.now.length);
    if (mine) { said.textContent = ''; clearTimeout(keeping); keeping = setTimeout(keep, 400); fill(saveSlot); }
    clearTimeout(checking); checking = setTimeout(check, mine ? 700 : 0);
    draw(); drawNotes();
  }
  /** Only where there are saved times it can belong to. */
  function otherTiming(on) { return Boolean(data.version && !data.broken && on) && timingOf(on) !== savedOn; }
  const dirty = () => data && (m.print(doc.now) !== saved || (otherTiming(timedOn) && doc.now.some((c) => c.start !== null)));
  function paintSaved() {
    const now = dirty();
    save.hidden = !now;
    el.classList.toggle('unsaved', now);
    if (now && said.textContent === '') say('Not saved yet');
    if (!now && said.textContent === 'Not saved yet') say('');
  }
  function say(what) { said.textContent = what; }

  function note(kind, ...content) { return h('div', { class: `notice ${kind}` }, content); }
  function drawNotes() {
    const out = [];
    if (newer) {
      out.push(h('div', { class: 'notice bad', role: 'alert' },
        h('p', {}, `${newer.author || 'Somebody'} saved a newer version while you were working. Yours is still here and is not saved.`),
        h('div', { class: 'buttons' },
          button('Keep mine', { onclick: () => { base = newer.data.version; wordsBase = newer.data.words.version; data = { ...data, waiting: newer.data.waiting, version: newer.data.version }; newer = null; drawNotes(); keep(); say('Press Save to put yours in its place. The other one stays in the history.'); save.focus(); } }),
          button('Use the saved one', { onclick: async () => {
            if (!await confirmDialog({ title: 'Drop what you did here?', text: 'The lines you changed and did not save will be gone.', yes: 'Use the saved one', no: 'Keep mine for now' })) return;
            drafts.clear(draftKey(ref)); take(newer.data); say('This is the saved version.');
          } }))));
    }
    if (data.broken) out.push(note('bad', h('p', {}, `${data.broken} Saving here puts a new file in its place; the old one stays in the history.`)));
    const moved = timedOn && typeof timedOn.count_in === 'number' ? data.count_in - timedOn.count_in : 0;
    if (Math.abs(moved) > 0.002 && doc.now.some((c) => c.start !== null)) {
      const way = moved > 0 ? 'later' : 'earlier'; const by = Math.abs(moved).toFixed(2);
      out.push(note('', h('p', {}, `The count-in is ${data.count_in.toFixed(2)} seconds now. It was ${timedOn.count_in.toFixed(2)} when these lines were timed, so they are ${by} seconds off.`),
        h('div', { class: 'buttons' },
          button(`Move all lines ${by} s ${way}`, { onclick: () => { timedOn = { ...timedOn, count_in: data.count_in }; app.change(m.shiftFrom(doc.now, 0, moved * 1000)); drawNotes(); } }),
          button('They are right', { onclick: () => { timedOn = { ...timedOn, count_in: data.count_in }; keep(); drawNotes(); say(''); paintSaved(); if (!save.hidden) save.focus(); } }))));
    }
    const track = sounds.find((s) => s.isBase);
    const onRecording = timedOn && sounds.find((s) => s.path === timedOn.path)?.clock === 'recording';
    if (track && onRecording && !app.checkedBase) {
      out.push(note('', h('p', {}, 'These lines were timed on the recording, not on the backing track. Play them with the backing track. If they are all early or late, move them all together under More, Move on the picture.'),
        h('div', { class: 'buttons' }, button('Play with the backing track', { onclick: () => { app.checkedBase = true; app.listen(track); setMode('watch'); drawNotes(); } }), button('They fit', { onclick: () => { app.checkedBase = true; drawNotes(); } }))));
    }
    keepFocus(notes, () => fill(notes, out));
  }

  // ── the sound, always at the bottom ────────────────────────────────────
  const footer = h('footer', { class: 'ly-foot' });
  const playBtn = button('Play', { class: 'ly-play', 'data-focus': 'ly-play', onclick: () => { until = null; snd.toggle({ whole: mode === 'watch' }); } });
  const seekTo = (at) => { snd.seek(at); view?.sought?.(at); };
  const backBtn = button('Back 3 s', { class: 'small', 'data-focus': 'ly-back', onclick: () => seekTo(snd.now() - 3) });
  const bar = h('input', { type: 'range', min: 0, max: 1, step: 0.05, value: 0, 'aria-label': 'Position in the song', oninput: () => seekTo(Number(bar.value)) });
  const clock = h('span', { class: 'ly-clock' });
  const speed = h('select', { 'aria-label': 'Speed', title: 'Speed', onchange: () => { device.rate = Number(speed.value); app.keepDevice(); } },
    [[1, '100%'], [0.8, '80%'], [0.65, '65%'], [0.5, '50%']].map(([v, label]) => h('option', { value: v, selected: v === device.rate }, label)));
  const soundBox = h('div', { class: 'ly-soundbox' });
  const soundBtn = button('Sound', { class: 'small', 'data-focus': 'ly-sound', 'aria-expanded': 'false', onclick: () => { showSound = !showSound; drawFooter(); } });
  function drawFooter() {
    if (!sounds.length) {
      fill(footer, h('p', {}, 'There is nothing to listen to yet. Put the words in now, and time them when a recording or the backing track is uploaded.'));
      return;
    }
    soundBtn.setAttribute('aria-expanded', showSound ? 'true' : 'false');
    keepFocus(footer, () => {
      fill(soundBox, showSound && soundPanel(app, () => { showSound = false; drawFooter(); soundBtn.focus(); }));
      if (!footer.contains(playBtn)) {
        fill(footer, soundBox, h('div', { class: 'ly-transport' }, playBtn, backBtn, bar, clock, speed, soundBtn), app.soundLine = h('p', { class: 'quiet ly-soundline' }), app.soundSaid);
      }
      fill(app.soundLine, soundLine(app));
    });
    paintTransport();
  }
  function paintTransport() {
    if (!data) return;
    playBtn.disabled = !snd.item;
    const at = snd.now(); const on = snd.playing();
    const label = on ? 'Pause' : 'Play';
    if (playBtn.textContent !== label) playBtn.textContent = label;
    playBtn.classList.toggle('on', on);
    const last = doc.now.reduce((t, c) => Math.max(t, c.end || 0), 0) / 1000;
    const total = Math.max(snd.end() || 0, last, 1);
    if (Number(bar.max) !== total) bar.max = total;
    bar.value = at;
    const text = `${m.stamp(at * 1000, 1)}`;
    if (clock.textContent !== text) { clock.textContent = text; bar.setAttribute('aria-valuetext', m.stamp(at * 1000, 0)); }
  }
  function run() { if (!frame && snd.playing()) frame = requestAnimationFrame(step); }
  function step() {
    frame = 0;
    if (!open) return;
    snd.tick();
    if (until !== null && snd.now() >= until) { until = null; snd.pause(); }
    paintTransport(); list.follow(snd.now({ heard: true }) * 1000); view?.tick?.();
    run();
  }

  // ── checks, from the same rules as everywhere else ─────────────────────
  function mapProblems(found, timed) {
    problems = new Map();
    for (const p of found) {
      const c = timed[p.cue];
      if (c) problems.set(c.id, [...(problems.get(c.id) || []), p.text]);
    }
  }
  async function check() {
    const timed = m.closed(doc.now).filter((c) => c.start !== null && c.text.trim());
    if (!timed.length) { problems = new Map(); list.paint(); return; }
    try {
      const { problems: found } = await ctx.api(`${path}/lyrics/check`, { method: 'POST', json: { cues: m.toServer(timed) } });
      if (!open) return;
      mapProblems(found, timed); list.paint(); view?.draw?.();
    } catch { /* the next change asks again */ }
  }

  // ── keeping and saving ─────────────────────────────────────────────────
  function keep() {
    clearTimeout(keeping);
    if (!data) return;
    if (dirty()) {
      drafts.set(draftKey(ref), { base, wordsBase, timedOn, cues: m.closed(doc.now).map(({ id, ...c }) => c) });
    } else drafts.clear(draftKey(ref));
  }
  async function store() {
    if (!data || !dirty()) return;
    if (newer) { notes.scrollIntoView(); notes.querySelector('button')?.focus(); return; }
    const plan = savePlan(doc.now, data);
    if (plan.stop) { refuse(plan); return; }
    const sent = doc.now; keep(); say('Saving');
    try {
      if (plan.words !== null) {
        const done = await ctx.api(`${path}/words`, { method: 'PUT', json: { base_version: wordsBase, text: plan.words } });
        wordsBase = done.version; data = { ...data, words: done };
      }
      if (plan.cues) {
        const on = timedOn && { path: timedOn.path, bar1: timedOn.bar1 ?? null, count_in: timedOn.count_in ?? null };
        const done = await ctx.api(`${path}/lyrics`, { method: 'PUT', json: { base_version: base, cues: plan.cues, ...(on ? { timed_on: on } : {}) } });
        base = done.version;
      }
    } catch (err) {
      say('Not saved'); keep();
      if (!err.conflict) {
        if (err.offline) { fill(saveSlot, note('bad', h('p', {}, 'You are offline, so this is not saved for the band yet. It is kept on this device. Press Save again when you are back.'))); return; }
        throw err;
      }
      const next = await ctx.api(`${path}/lyrics`);
      newer = { data: next, author: err.author }; drawNotes();
      return;
    }
    data = { ...data, version: base, broken: '', waiting: sent.filter((c) => c.start === null && c.text.trim()).map((c) => c.text) };
    saved = m.print(sent); if (plan.cues && timedOn) savedOn = timingOf(timedOn);
    keep(); paintSaved(); drawNotes();
    say(plan.left ? `Saved. ${plural(plan.left, 'line')} still to time.` : 'Saved');
    ctx.refresh().catch(() => { /* the song page catches up later */ });
  }
  function refuse(plan) {
    if (plan.stop === 'holes') {
      const n = plan.holes.length;
      fill(saveSlot, note('bad', h('p', {}, `${plural(n, 'line')} in the middle ${n === 1 ? 'has' : 'have'} no time yet, so this cannot be saved. It is kept on this device.`),
        h('div', { class: 'buttons' },
          button('Tap them now', { onclick: () => { fill(saveSlot); app.cursor = plan.holes[0]; setMode('tap'); view.redo?.(plan.holes[0]); } }),
          button('Space them out for me', { onclick: () => { fill(saveSlot); app.change(m.fillHoles(doc.now)); say('Spaced out. Check them, then save.'); } }))));
    } else {
      fill(saveSlot, note('bad', h('p', {}, plan.stop === 'empty' ? 'There are no words to save yet.'
        : 'The saved lines have times and none of these do. Time at least the first line, then save. Until then this is kept on this device.')));
    }
  }

  // ── leaving ────────────────────────────────────────────────────────────
  function leave() { if (history.state?.lyrics === ref) history.back(); else gone(); }
  function gone() {
    if (!open) return;
    keep(); open = false;
    clearTimeout(checking); cancelAnimationFrame(frame);
    view?.stop?.(); snd.destroy();
    window.removeEventListener('popstate', gone); window.removeEventListener('pagehide', keep);
    const unsaved = dirty();
    el.close(); el.remove();
    if (unsaved) toast('Not saved for the band yet. What you did is kept on this device.');
    onClose?.({ unsaved });
  }

  // ── keys ───────────────────────────────────────────────────────────────
  const typing = (t) => t && (/^(TEXTAREA|SELECT)$/.test(t.tagName) || (t.tagName === 'INPUT' && t.type !== 'range' && t.type !== 'checkbox'));
  el.addEventListener('keydown', (event) => {
    if (!data || document.querySelector('dialog.dialog')) return;
    if ((event.ctrlKey || event.metaKey) && !event.altKey) {
      const key = event.key.toLowerCase();
      if (key === 's') { event.preventDefault(); save.click(); return; }
      if (typing(event.target)) return;
      if (key === 'z') { event.preventDefault(); if (event.shiftKey) app.redo(); else app.undo(); } else if (key === 'y') { event.preventDefault(); app.redo(); }
      return;
    }
    if (typing(event.target) || event.altKey) return;
    if (view.key?.(event)) { event.preventDefault(); return; }
    // Space plays, except on something that Space itself presses.
    if (event.key === ' ' && !event.target.closest('button, summary, input, a, [role=slider]')) { event.preventDefault(); playBtn.click(); }
  });
  el.addEventListener('keyup', (event) => { if (data && !typing(event.target) && view?.keyup?.(event)) event.preventDefault(); });

  await load();
  return el;
}
