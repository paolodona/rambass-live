// Tempo, bar 1, the last bar and the sections, found by listening. One of these stays alive per
// song (editors/ear-room.js) while the cards around it are drawn again, so the sound and the place
// in it are kept. Song facts and Sections share it, each showing its own tabs.
import { h, fill, keepFocus } from '../lib/dom.js';
import { button, act, toast, problem, confirmDialog, tabStrip } from '../lib/ui.js';
import { solo } from '../lib/player.js';
import { pitchLine, onPitch } from '../lib/pitch.js';
import { songMedia } from '../lib/outputs.js';
import { onClick } from '../lib/onclick.js';
import { jobWidget } from '../lib/jobs.js';
import { clock, countInSeconds, rulerBar } from '../lib/clock.js';
import { songPath } from '../api.js';
import { Ear, openSound, soundAddress } from './arrangement-audio.js';
import { wave } from './arrangement-wave.js';
import * as R from './arrangement-rules.js';

export const sectionsKey = (ref) => `${ref}.sections`;
const earKey = (ref) => `${ref}.byear`;
const factsKey = (ref) => `${ref}.facts`;
const TABS = [['tempo', 'Tempo'], ['bar1', 'Bar 1'], ['last', 'Last bar'], ['sections', 'Sections']];
const measured = (facts) => Number(facts.bpm) > 0 && Number(facts.bpm) !== 120;   // 120 is what a new song starts with
const lines = (list) => list.map((s) => h('span', { class: 'line' }, s));

/** The tabs that are judged against the grid. */
const ON_GRID = ['last', 'sections'];
/** What tempo and bar 1 are measured on: the original recording, or the finished base where the
 *  base is the song. Nothing else stands in. */
export function theSound(song) {
  const rec = songMedia(song).find((o) => o.kind === 'audio' && o.path.startsWith('source/'));
  if (rec) return rec;
  const base = onClick(song);
  return base?.path.startsWith('render/') ? base : null;
}
export const soundFor = (song, tab) => (ON_GRID.includes(tab) ? onClick(song) : theSound(song));

export function byEar(first, firstCtx) {
  let song = first; let ctx = firstCtx;
  const { ref } = song;
  const kept = ctx.drafts.get(earKey(ref)) || {};
  const st = { tab: null, guess: null, trial: Number(kept.trial) || null, barOne: kept.barOne || {}, taps: [], tapped: null, kind: 0, picked: null, info: { recording: null, tempo_changes: [] }, output: null, sound: null, repeat: false, notice: '', shown: TABS.map(([key]) => key) };
  let base = song.sections || []; let rows = R.toRows(base);
  const ear = new Ear();
  const status = h('p', { class: 'player-note', role: 'status' });
  const slot = h('div', { class: 'slot' });
  const panel = h('div', { class: 'ear-panel', role: 'tabpanel' });
  const tabs = h('div', { class: 'tabs ear-tabs', role: 'tablist', 'aria-label': 'What to work out' });
  const top = h('div', { class: 'ear-top' }, h('p', { class: 'loading' }, 'Opening the tools'));
  const where = h('p', { class: 'ear-where' });
  const transport = h('div', { class: 'ear-transport' });
  const steps = h('div', { class: 'ear-steps' });
  let paints = []; let lastBeat = null; let loading = 0; let stopped = false;

  // what is where ------------------------------------------------------------------------
  const facts = () => song.facts;
  const sig = () => R.signature(facts());
  const saved = () => Number(facts().bpm) || 120;
  const onGrid = () => Boolean(st.output && st.output.path === song.on_click?.path);
  const bpm = () => (!onGrid() && st.trial) || saved();
  /** This tab is judged against the grid and the recording is not on it: nothing plays. */
  const blocked = () => ON_GRID.includes(st.tab) && !onClick(song) && Boolean(theSound(song));
  const clockName = () => st.output && st.output.clock;
  /** What was measured in this very recording, or null. The stems are the recording, taken apart. */
  function known() {
    const r = st.info.recording; const path = st.output && st.output.path;
    if (!r || !path || !r.anchors.length || !(path.startsWith('stems/') || path === `source/${r.source}`)) return null;
    return r.anchors;
  }
  const mine = () => (st.output ? st.barOne[st.output.path] : undefined);
  const ofTheRecording = () => Boolean(st.output && /^(source|stems)\//.test(st.output.path));
  /** Bar 1 as the site heard it, while nobody has marked or saved one. */
  const suggested = () => st.guess !== null && mine() === undefined && !known() && ofTheRecording();
  function barOne() {
    if (mine() !== undefined) return mine();
    if (known()) { const a = known()[0]; return a.at - R.toBeats(a, sig().num) * (60 / saved()) * (4 / sig().den); }
    if (suggested()) return st.guess;
    return clockName() === 'show' ? countInSeconds(facts()) : 0;
  }
  const placed = () => !st.output || mine() !== undefined || Boolean(known()) || suggested() || clockName() !== 'recording';
  /** A steady click: on the original it is what tempo and bar 1 are judged against, and on the
   *  stretched recording it is where the beats are. */
  function grid() {
    if (st.info.tempo_changes.length) return null;
    return R.makeGrid({ bpm: bpm(), ...sig(), barOne: barOne() });
  }
  let g = grid();
  const beatNow = () => Math.max(0, Math.round(g.beatAt(ear.now)));
  const posNow = () => R.toBar(beatNow(), g.num);
  const barNow = () => Math.max(1, Math.floor(g.beatAt(ear.now) / g.num + 0.02) + 1);
  const timeOf = (p) => Math.max(0, g.timeAt(R.toBeats(p, g.num)));

  // the drafts ---------------------------------------------------------------------------
  function keepRows() {
    if (R.changedSections(rows, song.sections)) ctx.drafts.set(sectionsKey(ref), { base, rows }); else ctx.drafts.clear(sectionsKey(ref));
  }
  function keepEar() {
    if (st.trial || Object.keys(st.barOne).length) ctx.drafts.set(earKey(ref), { trial: st.trial, barOne: st.barOne }); else ctx.drafts.clear(earKey(ref));
  }
  function readRows() {
    const draft = ctx.drafts.get(sectionsKey(ref)); const now = song.sections || [];
    if (!draft || !Array.isArray(draft.rows)) { base = now; rows = R.toRows(now); return; }
    if (R.sameSections(draft.base, now)) { base = now; rows = draft.rows; return; }
    rows = R.rebase(draft.base, draft.rows, now); base = now; keepRows();
    st.notice = R.changedSections(rows, now) ? 'Somebody saved other sections while you were working. Both are together here. Look them over, then save.' : '';
  }

  // the sound ------------------------------------------------------------------------------
  const picture = wave(() => ({ sound: st.sound, seconds: ear.seconds, now: ear.now, grid: g, facts: facts(), rows: R.live(rows), lastBar: Number(facts().bars) || 0, picked: st.picked }), {
    seek: (t) => ear.seek(t),
    move: (row, to) => { Object.assign(row, to); st.picked = row.id; touched(); },
    pick: (row) => { st.picked = row.id; setTab('sections'); ear.seek(timeOf(row)); el.querySelector(`#name-${row.id}`)?.scrollIntoView({ block: 'nearest' }); },
  });
  const alone = () => (Number(facts().bars) || 64) * g.num * g.step;

  function loopHere() {
    if (!st.repeat || !g) return null;
    if (st.tab === 'sections') {
      const at = beatNow(); const all = R.live(rows); const i = all.findLastIndex((r) => R.toBeats(r, g.num) <= at);
      if (i >= 0) {
        const next = all[i + 1]; const end = next ? timeOf(next) : Number(facts().bars) ? g.timeAt(facts().bars * g.num) : ear.seconds;
        if (end - timeOf(all[i]) > 0.5) return { from: timeOf(all[i]), to: end };
      }
    }
    const from = (barNow() - 1) * g.num;
    return { from: Math.max(0, g.timeAt(from)), to: Math.max(0.5, g.timeAt(from + 4 * g.num)) };
  }
  async function toggle() {
    if (ear.playing) { ear.pause(); return; }
    if (blocked()) return;
    ear.loop = loopHere();
    try { await ear.play(); } catch (err) { status.textContent = 'The sound would not start. Press Play again.'; console.error(err); }
  }
  async function playFrom(seconds) { ear.pause(); await ear.seek(seconds); await toggle(); }
  /** Is it this section that can be heard now? */
  function sounding(row) {
    if (!ear.playing || !g) return false;
    const now = ear.now + 0.05;
    return R.live(rows).findLast((r) => timeOf(r) <= now) === row;
  }

  async function open(output, { keepTaps = false } = {}) {
    const turn = loading += 1;
    ear.pause(); st.output = output || null; st.sound = null;
    if (!keepTaps) st.taps = [];
    if (!output) { regrid(); ear.use(null, g ? alone() : 60); drawTop(); redraw(); return; }
    drawTop();
    try {
      const found = await openSound(ref, output, { say: (text) => { if (turn === loading) status.textContent = text; }, alive: () => turn === loading });
      if (!found || turn !== loading) return;
      st.sound = found; status.textContent = ''; ear.use(found.sound, found.seconds);
    } catch (err) {
      if (turn !== loading) return;
      fill(status, problem(err), button('Try again', { onclick: () => open(output) }));
      regrid(); ear.use(null, g ? alone() : 60);
    }
    regrid(); drawTop(); redraw();
  }

  /** The same recording as another copy (the other pitch): from the same moment, playing on if it
   *  was. `open` keeps the place; the loop is laid again from it. The taps stay too: the same
   *  band on the same clock, so somebody tapping the tempo does not start over for a flick. */
  async function again(output) {
    const playing = ear.playing;
    await open(output, { keepTaps: true });
    if (playing && st.output === output && st.sound && !ear.playing) await toggle();
  }
  // One set of tools per song is ever made (ear-room.js), so this is never many. Put away, they
  // catch up in attach().
  onPitch(ref, () => {
    if (stopped) return;
    drawTop();
    if (st.output && st.output.shift && st.sound?.key !== soundAddress(ref, st.output).key) again(st.output);
  });

  // drawing --------------------------------------------------------------------------------
  function regrid() {
    const was = g && ear.at ? g.beatAt(ear.at) : null;
    g = grid(); ear.grid = g; lastBeat = null;
    if (!st.output && g && was !== null) { ear.use(null, alone()); ear.at = Math.max(0, g.timeAt(was)); }
  }
  /** After a change of tempo or bar 1: the click moves at once, also while it plays. */
  function retune() { regrid(); keepEar(); ear.again(); redraw(); }
  function touched() { keepRows(); redraw(); }
  function redraw() { drawPanel(); picture.refresh(); paint(true); }

  function paint(force = false) {
    if (!g) return;
    const k = Math.floor(g.beatAt(ear.now) + 0.02);
    where.lastChild.textContent = `${clock(ear.now)} of ${clock(ear.seconds)}`;
    if (!force && k === lastBeat) return;
    lastBeat = k;
    const p = R.toBar(k, g.num); const ruler = rulerBar(p.bar, facts());
    where.firstChild.textContent = ruler < 1 ? 'Before the song' : `Bar ${ruler} beat ${p.beat}`;
    for (const fn of paints) fn();
  }
  let frame = 0;
  const run = () => { frame = 0; if (!el.isConnected) { ear.pause(); return; } picture.follow(); paint(); if (ear.playing) frame = requestAnimationFrame(run); };
  const playWord = h('span', {}, 'Play');
  ear.addEventListener('play', () => { playWord.textContent = 'Pause'; paint(true); if (!frame) frame = requestAnimationFrame(run); });
  ear.addEventListener('pause', () => { playWord.textContent = 'Play'; picture.moved(); paint(true); });
  ear.addEventListener('seeked', () => { st.taps = []; if (st.repeat) { ear.loop = loopHere(); } picture.moved(); paint(true); });

  const press = (label, on, run_, key) => button(label, { class: 'small toggle', 'aria-pressed': String(on), 'data-focus': key, onclick: run_ });
  fill(where, h('strong', {}, ''), h('span', {}, ''));
  function drawTop() {
    const step = (label, say, by) => button(label, { class: 'small', 'aria-label': say, 'data-focus': `ear-${say}`, onclick: () => ear.seek(Math.max(0, g.timeAt(Math.round(g.beatAt(ear.now)) + by()))) });
    keepFocus(top, () => fill(top,
      !st.output && !blocked() && h('p', { class: 'quiet' }, 'There is no recording of this song here yet: one can be uploaded above. Without it you still have the click, and you can tap along to the song playing somewhere else.'),
      blocked() && h('div', { class: 'notice' }, h('p', {}, `Nothing plays here: ${song.on_click?.why || 'the recording is not on the click.'}`), lineUp()),
      st.output && h('p', { class: 'quiet' }, onGrid() ? (st.output.path.startsWith('render/') ? 'Playing: the backing track.' : 'Playing: the recording stretched onto the click.') : 'Playing: the original recording, as it was. The click is steady, for judging tempo and bar 1.'),
      st.output && pitchLine(ref, st.output) && h('p', { class: 'quiet' }, pitchLine(ref, st.output)),
      suggested() && h('p', { class: 'notice' }, 'Bar 1 here was found by the site and nobody has checked it. Listen, then save it in the Bar 1 tab.'),
      st.info.tempo_changes.length > 0 && h('p', { class: 'notice' }, 'The tempo changes inside this song. The click and the bars here only work with one tempo, so they are off.'),
      status));
    keepFocus(transport, () => fill(transport, g && [button(playWord, { class: 'primary ear-play', 'data-focus': 'ear-play', disabled: blocked(), onclick: toggle }), where]));
    keepFocus(steps, () => fill(steps, g && [
          // To the bar line: that is where most parts begin. The beats are for the rest.
          step('−1 bar', 'Back one bar', () => -(beatNow() % g.num || g.num)), step('−1 beat', 'Back one beat', () => -1), step('+1 beat', 'Forward one beat', () => 1), step('+1 bar', 'Forward one bar', () => g.num - (beatNow() % g.num)),
          press('Click', ear.clicking, (e) => { ear.clicking = !ear.clicking; e.currentTarget.setAttribute('aria-pressed', String(ear.clicking)); ear.again(); }, 'ear-click'),
          press('Repeat', st.repeat, (e) => { st.repeat = !st.repeat; e.currentTarget.setAttribute('aria-pressed', String(st.repeat)); ear.loop = loopHere(); ear.again(); }, 'ear-repeat'),
          button('Zoom out', { class: 'small', 'data-focus': 'ear-out', onclick: () => picture.zoom(0.4) }), button('Zoom in', { class: 'small', 'data-focus': 'ear-in', onclick: () => picture.zoom(2.5) })]));
  }
  /** The button that gets the recording onto the click, where a job can. */
  let job = null;
  function lineUp() {
    const kind = song.on_click?.kind;
    if (!kind) return null;
    if (job?.kind !== kind) { job?.destroy(); job = { kind, ...jobWidget({ ref, kind, ctx, params: song.on_click.params, label: 'Line the recording up', again: 'Line the recording up', primary: false, onDone: () => ctx.refresh() }) }; }
    return job.el;
  }
  /** The sound of this tab is another file, on another clock: stay in the same bar. */
  async function hear(tab) {
    const next = soundFor(song, tab);
    if (next?.path === st.output?.path && next?.sha256 === st.output?.sha256) { regrid(); drawTop(); redraw(); ear.again(); return; }
    const beat = g ? g.beatAt(ear.now) : 0;
    await open(next);
    if (g) await ear.seek(Math.max(0, g.timeAt(beat)));
  }
  function setTab(name) {
    if (st.tab === name || !st.shown.includes(name)) return;
    st.tab = name; st.notice = st.notice && name === 'sections' ? st.notice : '';
    slot.replaceChildren();
    drawTabs();   // at once: the panel follows when its sound has loaded
    if (st.repeat) ear.loop = loopHere();
    hear(name);
  }
  function drawTabs() {
    tabStrip(tabs, TABS.filter(([key]) => st.shown.includes(key)), st.tab, setTab, 'tab');
    panel.setAttribute('aria-labelledby', `tab-${st.tab}`);
  }
  function drawPanel() {
    paints = [];
    drawTabs();
    if (g) keepFocus(panel, () => fill(panel, { tempo: tempoPanel, bar1: barOnePanel, last: lastPanel, sections: sectionsPanel }[st.tab]()));
    else keepFocus(panel, () => fill(panel));
  }
  /** A button whose words follow the marker. */
  function live(words, props) { const b = button('', props); const fn = () => { b.textContent = words(); }; paints.push(fn); fn(); return b; }

  // tempo ------------------------------------------------------------------------------------
  function tempoPanel() {
    const kinds = R.tapKinds(sig()); const kind = kinds[st.kind] || kinds[0];
    const kindBox = h('select', { 'data-focus': 'tap-kind', onchange: () => { st.kind = Number(kindBox.value); st.tapped = R.tapTempo(st.taps, kinds[st.kind].quarters); redraw(); } },
      kinds.map((k, i) => h('option', { value: i, selected: i === st.kind }, k.label)));
    const says = h('p', { role: 'status', class: 'ear-says' });
    const try_ = h('div', { class: 'buttons' });
    const tapWords = () => {
      const t = st.tapped; const now = saved();
      if (!t) { says.textContent = st.taps.length ? `${st.taps.length} ${st.taps.length === 1 ? 'tap' : 'taps'}. Keep going.` : 'Tap at least 8 times. 40 is much better than 10.'; fill(try_); return; }
      const fine = t.plusMinus < 0.1 ? 2 : 1; const found = t.bpm.toFixed(fine);
      const agree = Math.abs(t.bpm - now) <= Math.max(t.plusMinus, 0.02);
      const twice = [2, 0.5].find((f) => Math.abs(t.bpm - now * f) < Math.max(t.plusMinus, now * f * 0.02));
      fill(says, h('strong', {}, `${found} BPM, give or take ${t.plusMinus.toFixed(fine)}. `),
        `${t.used} taps, about ${Math.round(t.spreadMs)} ms from an even beat${t.dropped ? `, ${t.dropped} left out` : ''}. `,
        agree ? `That agrees with ${R.showBpm(now)}. Keep it: tapping is not more exact than that.`
          : twice ? `That is ${twice === 2 ? 'twice' : 'half'} what the song says. Maybe you tapped every ${twice === 2 ? 'half beat' : 'second beat'}.`
            : `The song says ${R.showBpm(now)}. ${R.slip(t.bpm, now, facts()).toFixed(1)} seconds apart by the end.`);
      fill(try_, button(`Try ${found} with the click`, { 'data-focus': 'tap-try', onclick: () => { st.trial = Number(found); retune(); } }),
        button('Start over', { 'data-focus': 'tap-over', onclick: () => { st.taps = []; st.tapped = null; tapWords(); tapButton.focus(); } }));
    };
    const tapButton = button('Tap', { class: 'ear-tap', 'data-focus': 'ear-tap',
      onpointerdown: (e) => { if (!e.button) tap(e.timeStamp); }, onclick: (e) => { if (e.detail === 0) tap(e.timeStamp); } });
    tapNow = (at) => {
      if (st.taps.length && at / 1000 - st.taps[st.taps.length - 1] > 4) st.taps = [];
      st.taps.push(at / 1000); st.tapped = R.tapTempo(st.taps, kind.quarters); tapWords();
      tapButton.classList.add('hit'); setTimeout(() => tapButton.classList.remove('hit'), 90);
    };
    tapWords();

    const number = h('input', { id: 'ear-bpm', inputmode: 'decimal', value: R.showBpm(bpm()), 'data-focus': 'ear-bpm', autocomplete: 'off', onchange: () => {
      const n = Number(number.value.trim().replace(',', '.'));
      if (n > 20 && n <= 300) { st.trial = Math.abs(n - saved()) < 1e-6 ? null : n; retune(); } else { number.setAttribute('aria-invalid', 'true'); number.focus(); }
    } });
    const nudge = (by) => button(`${by > 0 ? '+' : '−'}${Math.abs(by)}`, { class: 'small', 'aria-label': `Click ${Math.abs(by)} BPM ${by > 0 ? 'faster' : 'slower'}`, 'data-focus': `bpm${by}`, onclick: () => {
      const n = Number((bpm() + by).toFixed(2)); st.trial = Math.abs(n - saved()) < 1e-6 ? null : n; retune();
    } });
    const here = h('div', { class: 'slot' });
    const one = saved() * 1.01;
    return [
      h('p', {}, measured(facts()) ? `The song says ${R.showBpm(saved())} BPM.` : `The song says ${R.showBpm(saved())} BPM, which may only be the starting value.`,
        ` It has to be exact: 1% wrong is ${R.slip(saved(), one, facts()).toFixed(1)} seconds by the end of the song.`),
      h('h4', {}, 'Tap it'),
      h('label', { class: 'pick' }, 'One tap is', kindBox),
      tapButton, says, try_,
      h('h4', {}, 'Hear it'),
      !placed() && h('p', { class: 'notice' }, 'Nobody has said where bar 1 is in this recording, so the click may start between two beats. ', button('Find bar 1 first', { class: 'small', 'data-focus': 'to-bar1', onclick: () => setTab('bar1') })),
      h('div', { class: 'field' }, h('label', { for: 'ear-bpm' }, 'Tempo of the click (BPM)'),
        h('div', { class: 'ear-nudge' }, nudge(-0.1), nudge(-0.01), number, nudge(0.01), nudge(0.1))),
      h('p', { class: 'quiet' }, 'Near the start almost any tempo sounds right. Listen late in the song: is the click still on the beat? A band moves a little around a steady click; what counts is that it does not run away. If it does, stop exactly on a beat and say so: first after about a minute, then again near the end.'),
      h('div', { class: 'buttons' },
        button('Listen near the end', { 'data-focus': 'ear-end', onclick: () => playFrom(Math.max(0, g.timeAt(((Number(facts().bars) || Math.floor(g.beatAt(ear.seconds) / g.num) - 2) - 8) * g.num))) }),
        button('The marker is exactly on a beat', { 'data-focus': 'ear-beat', onclick: () => {
          const found = R.tempoFromBeat(g, ear.now, bpm());
          if (!found) { fill(here, h('p', { class: 'notice' }, 'This only works further into the song, after bar ', rulerBar(5, facts()), '. The later, the more exact.')); return; }
          st.trial = Number(found.bpm.toFixed(3)); if (Math.abs(st.trial - saved()) < 1e-3) st.trial = null;
          retune();
          st.said = `Now the click is at ${R.showBpm(bpm())} BPM and a beat falls at the marker.${Math.abs(found.off) > 0.3 ? ' It was almost half a beat away, so check that it is not the wrong beat.' : ''}`;
          redraw(); st.said = '';
        } })),
      here, st.said && h('p', { role: 'status' }, st.said),
      st.trial && h('div', { class: 'notice' }, h('p', {}, `You are trying ${R.showBpm(st.trial)} BPM. Nothing is saved: the song still says ${R.showBpm(saved())}.`),
        h('div', { class: 'buttons' },
          button(`Save ${R.showBpm(st.trial)} as the tempo`, { class: 'primary', 'data-focus': 'bpm-save', onclick: (e) => save(e.currentTarget, { bpm: Number(st.trial.toFixed(3)) }, {
            title: `Change the tempo to ${R.showBpm(st.trial)}?`, first: `The song says ${R.showBpm(saved())} now${measured(facts()) ? ', which somebody put there. Only change it if you heard the difference late in the song' : ''}.`,
            yes: 'Change the tempo', no: `Keep ${R.showBpm(saved())}`, done: 'Tempo saved', after: () => { st.trial = null; keepEar(); } }) }),
          button(`Back to ${R.showBpm(saved())}`, { 'data-focus': 'bpm-back', onclick: () => { st.trial = null; retune(); } }))),
    ];
  }
  let tapNow = () => {};
  const tap = (at) => tapNow(at);

  // bar 1 --------------------------------------------------------------------------------------
  function barOnePanel() {
    if (!st.output) return [h('p', {}, 'Bar 1 is found in a recording, and there is none here yet.')];
    const nudge = (ms) => button(`${ms > 0 ? '+' : '−'}${Math.abs(ms)} ms`, { class: 'small', 'aria-label': `Bar 1 ${Math.abs(ms)} milliseconds ${ms > 0 ? 'later' : 'earlier'}`, 'data-focus': `one${ms}`, onclick: () => putOne(barOne() + ms / 1000) });
    const putOne = (t) => { st.barOne[st.output.path] = Math.max(0, Number(t.toFixed(4))); retune(); };
    const beats = (n) => putOne(barOne() + n * g.step);
    const move = (n, label) => button(label, { class: 'small', 'data-focus': `one-beat${n}`, onclick: () => beats(n) });
    // The ear wins: a mark can always be saved, over measured beats too.
    const canSave = ofTheRecording() && (mine() !== undefined || suggested());
    const from = mine() !== undefined ? 'You marked it.' : known() ? (known().length > 1 ? 'It was measured before, for the drum work.' : 'It is saved with the song.')
      : suggested() ? 'The site found it by itself. Listen: does the click start on the first beat?'
      : clockName() === 'recording' ? 'Nobody has marked it in this recording yet.' : clockName() === 'show' ? 'It comes after the count-in.' : 'A backing track starts on bar 1.';
    return [
      h('p', {}, `Bar 1 is the first beat the band plays, bar ${rulerBar(1, facts())} in Reaper.`),
      h('p', {}, h('strong', {}, placed() ? `Now at ${barOne().toFixed(2)} seconds. ` : ''), from),
      h('div', { class: 'buttons' },
        button('Bar 1 is at the marker', { class: 'primary', 'data-focus': 'one-here', onclick: () => putOne(ear.now) }),
        button('Listen from bar 1', { 'data-focus': 'one-hear', onclick: () => playFrom(Math.max(0, barOne())) }),
        button('Look closer', { 'data-focus': 'one-near', onclick: async () => { if (placed()) await ear.seek(barOne()); picture.near(300); } })),
      h('div', { class: 'ear-steps' }, nudge(-50), nudge(-10), nudge(10), nudge(50)),
      g && h('div', { class: 'ear-steps' }, move(-1, 'A beat earlier'), move(-0.5, 'Half a beat earlier'), move(0.5, 'Half a beat later'), move(1, 'A beat later')),
      canSave && h('div', { class: 'buttons' }, button('Save bar 1 with the song', { class: 'primary', 'data-focus': 'one-save', onclick: saveBarOne })),
      mine() !== undefined && h('div', { class: 'buttons' }, button('Forget my bar 1', { class: 'small', 'data-focus': 'one-forget', onclick: () => { delete st.barOne[st.output.path]; retune(); } })),
      h('p', { class: 'quiet' }, 'Click and first hit should sound like one.'),
      mine() !== undefined && h('p', { class: 'quiet' }, canSave ? 'Kept in this browser only until you save it.' : 'Kept in this browser only: this is not the recording of the song.'),
    ];
  }

  async function saveBarOne() {
    const measuredBeats = (st.info.recording?.anchors.length || 0) > 1;
    if (measuredBeats && !await confirmDialog({ title: `Put bar 1 at ${barOne().toFixed(2)} seconds?`, text: 'The beats are measured again from your bar 1, and the recording and the drums are lined up again. That takes a few minutes, and Sections plays nothing until it is done.', yes: 'Save bar 1', no: 'Not yet' })) return;
    try {
      st.info = await ctx.api(`${songPath(ref)}/bar-one`, { method: 'PUT', json: { at: Number(barOne().toFixed(3)) } });
    } catch (err) { fill(status, problem(err)); return; }
    delete st.barOne[st.output.path]; st.guess = null;
    toast(measuredBeats ? 'Bar 1 saved. The beats are being measured again.' : 'Bar 1 saved with the song');
    retune(); drawTop();
    ctx.refresh();
  }

  // the last bar ---------------------------------------------------------------------------------
  function lastPanel() {
    const bars = Number(facts().bars) || 0;
    const later = () => R.live(rows).find((r) => r.bar > barNow());
    const warn = h('p', { class: 'field-bad' });
    paints.push(() => { const l = later(); warn.textContent = l ? `${l.name} starts after bar ${rulerBar(barNow(), facts())}.` : ''; });
    return [
      h('p', {}, bars ? h('strong', {}, `The band stops in bar ${rulerBar(bars, facts())}. `) : h('strong', {}, 'Nobody has said where the band stops. '),
        bars ? `That is ${bars} bars without the count-in.` : ''),
      h('p', {}, 'Listen for the last hit, stop there, and check the bar. What comes after, a held note, a voice, silence, is not the song. That is why the site never takes this from the length of the file.'),
      h('div', { class: 'buttons' },
        live(() => `The band stops in bar ${rulerBar(barNow(), facts())}`, { class: 'primary', 'data-focus': 'last-here', onclick: (e) => {
          const n = barNow();
          if (n === bars) { toast('That is what the song says already'); return; }
          save(e.currentTarget, { bars: n }, { title: `The band stops in bar ${rulerBar(n, facts())}?`, first: `The song will have ${n} bars without the count-in${bars ? `, instead of ${bars}` : ''}.`, yes: 'Save the last bar', no: 'Not yet', done: 'Last bar saved' });
        } }),
        button(bars ? 'Listen to the last bars' : 'Listen near the end', { 'data-focus': 'last-hear', onclick: () => playFrom(bars ? timeOf({ bar: Math.max(1, bars - 3), beat: 1 }) : Math.max(0, ear.seconds - 40)) })),
      warn, unsavedRows() && h('p', { class: 'quiet' }, 'You also have changes to the sections that are not saved.'),
    ];
  }

  // sections ---------------------------------------------------------------------------------------
  const unsavedRows = () => R.changedSections(rows, song.sections);
  function sectionsPanel() {
    const bad = R.sectionProblems(rows, facts()); const notes = [];
    const paintRows = () => { for (const fn of notes) fn(); };
    const hasDrums = song.pieces.some((p) => p.key === 'drums');
    const settings = (row) => (row.was ? R.drumSettings((song.sections || []).find((s) => s.bar === row.was.bar && Number(s.beat || 1) === row.was.beat) || {}) : '');
    const item = (row) => {
      if (row.gone) return h('li', { class: 'ear-row gone' }, h('span', {}, `${row.name} is deleted when you save. ${settings(row)}`), button('Put it back', { class: 'small', 'data-focus': `back-${row.id}`, onclick: () => { row.gone = false; touched(); } }));
      const name = h('input', { id: `name-${row.id}`, value: row.name, maxlength: 60, autocomplete: 'off', 'data-focus': `name-${row.id}`, 'aria-label': 'Name', 'aria-describedby': `note-${row.id}`,
        onfocus: () => pick(row), oninput: () => { row.name = name.value; keepRows(); paintRows(); picture.refresh(); } });
      const count = Number(facts().count_in_bars) || 0;
      const part = (label, value, set) => {
        const input = h('input', { value, inputmode: 'decimal', autocomplete: 'off', 'data-focus': `${label}-${row.id}`, onfocus: () => pick(row), onchange: () => {
          const n = Number(input.value.trim().replace(',', '.')); if (Number.isFinite(n)) set(n);
          // Not drawn again here: the press that left this box may be on its way to a button.
          keepRows(); paintRows(); picture.refresh();
        } });
        return h('label', { class: 'ear-num' }, label, input);
      };
      const note = h('p', { class: 'quiet', id: `note-${row.id}` });
      const long = h('span', { class: 'ear-long', title: 'How long this section is' });
      notes.push(() => { long.textContent = R.sectionLengths(rows, facts())[row.id] || ''; });
      notes.push(() => {
        const wrong = R.sectionProblems(rows, facts())[row.id];
        note.className = wrong ? 'field-bad' : 'quiet'; note.textContent = wrong || R.nameNote(row, rows);
        if (wrong) name.setAttribute('aria-invalid', 'true'); else name.removeAttribute('aria-invalid');
      });
      const who = () => name.value || 'this section';
      // The section's own button: it starts the section, and while that sounds it stops it.
      const icon = h('path', {});
      const hear = button(h('svg', { viewBox: '0 0 24 24', class: 'mark play', 'aria-hidden': 'true', focusable: 'false' }, icon), { class: 'small', 'data-focus': `hear-${row.id}`, onclick: () => {
        pick(row);
        if (sounding(row)) ear.pause(); else playFrom(timeOf(row));
      } });
      const paintHear = () => {
        const on = sounding(row);
        icon.setAttribute('d', on ? 'M7 6h2.5v12H7zM14.5 6H17v12h-2.5z' : 'M8 5.5v13l10-6.5z');
        hear.setAttribute('aria-pressed', String(on));
        hear.setAttribute('title', on ? 'Stop' : 'Listen from here');
        hear.setAttribute('aria-label', on ? `Stop ${who()}` : `Listen from ${who()}`);
      };
      paints.push(paintHear); paintHear();
      return h('li', { class: `ear-row${st.picked === row.id ? ' on' : ''}`, 'data-id': row.id },
        name, part('Bar', row.bar + count, (n) => { row.bar = n - count; }), part('Beat', Number(row.beat.toFixed(3)), (n) => { row.beat = n; }),
        hear, long,
        h('div', { class: 'buttons ear-more' },
          live(() => `Move to ${R.sayPosition(posNow(), facts())}`, { class: 'small', 'data-focus': `move-${row.id}`, onclick: () => { Object.assign(row, posNow()); st.picked = row.id; touched(); } }),
          button('Delete', { class: 'small', 'aria-label': `Delete ${who()}`, 'data-focus': `del-${row.id}`, onclick: () => {
            if (row.was) row.gone = true; else rows = rows.filter((r) => r !== row);
            touched(); (panel.querySelector(`[data-focus="back-${row.id}"]`) || addButton).focus();
          } })), note);
    };
    const addButton = live(() => `Start a section at ${R.sayPosition(posNow(), facts())}`, { class: 'primary', 'data-focus': 'sec-add', onclick: () => {
      const at = posNow();
      const there = R.live(rows).find((r) => r.bar === at.bar && r.beat === at.beat);
      const row = there || R.newRow('', at);
      if (!there) rows.push(row);
      st.picked = row.id; touched(); panel.querySelector(`#name-${row.id}`)?.focus();
    } });
    const saveButton = button('Save the sections', { class: 'primary', 'data-focus': 'sec-save', onclick: () => {
      const wrong = R.sectionProblems(rows, facts()); const firstBad = R.live(rows).find((r) => wrong[r.id]);
      if (firstBad) { touched(); panel.querySelector(`#name-${firstBad.id}`)?.focus(); return; }
      act(saveButton, slot, async () => {
        const page = await ctx.api(`${songPath(ref)}/sections`, { method: 'PUT', json: { base_version: song.version, sections: R.toSend(rows) } });
        ctx.drafts.clear(sectionsKey(ref)); st.notice = ''; take(page); toast(page.remaking?.length ? 'Sections saved. The drum part is being made again.' : 'Sections saved'); await ctx.refresh();
      }, { kept: 'Your sections are still here.', onReload: ctx.refresh });
    } });
    const foot = h('div', { class: 'ear-foot' });
    const paintFoot = () => {
      const unsaved = unsavedRows(); foot.hidden = !unsaved;
      if (!unsaved || foot.childNodes.length) return;
      fill(foot, h('p', {}, 'These changes are not saved yet.'), lines(R.consequences(song, { sections: R.live(rows) })),
        h('div', { class: 'buttons' }, saveButton, button('Undo all my changes', { 'data-focus': 'sec-undo', onclick: () => { ctx.drafts.clear(sectionsKey(ref)); st.notice = ''; readRows(); slot.replaceChildren(); redraw(); addButton.focus(); } })));
    };
    notes.push(paintFoot);
    const shownRows = [...rows].sort((a, b) => a.bar - b.bar || a.beat - b.beat);
    const out = [
      st.notice && h('p', { class: 'notice', role: 'status' }, st.notice),
      h('p', {}, 'Play, stop where a new part begins, and start a section there. You can drag the names above the sound, or choose one here to move or delete it. A part may start in the middle of a bar.'),
      !placed() && h('p', { class: 'notice' }, 'Nobody has said where bar 1 is in this recording, so these bars may be off. ', button('Find bar 1 first', { class: 'small', 'data-focus': 'to-bar1', onclick: () => setTab('bar1') })),
      h('div', { class: 'buttons' }, addButton),
      h('p', { class: 'quiet' }, hasDrums ? 'The same name means exactly the same part: the drums of all the sections called chorus come out identical. If the second one is played differently, give it its own name: verse-1, verse-2.'
        : 'Use the same name only for parts that are played exactly the same. If the second one is different, give it its own name: verse-1, verse-2.'),
      h('ol', { class: 'plain-list ear-rows', 'aria-label': R.sectionCount(rows) }, shownRows.map(item)), foot,
    ];
    paintRows();
    if (Object.keys(bad).length && !foot.hidden) saveButton.setAttribute('aria-describedby', `note-${Object.keys(bad)[0]}`);
    return out;
  }
  function pick(row) {
    if (st.picked === row.id) return;
    st.picked = row.id;
    for (const li of panel.querySelectorAll('li')) li.classList.toggle('on', li.getAttribute('data-id') === row.id);
    picture.refresh();
  }

  // saving a fact ----------------------------------------------------------------------------------
  async function save(btn, changed, { title, first: lead, yes, no, done, after = () => {} }) {
    ear.pause();
    if (!await confirmDialog({ title, text: lines([lead, ...R.consequences(song, changed)]), yes, no })) { btn.focus(); return; }
    await act(btn, slot, async () => {
      const page = await ctx.api(`${songPath(ref)}/facts`, { method: 'PATCH', json: { base_version: song.version, ...changed } });
      // What was typed for this fact in the form above has been overtaken; the rest stays.
      const typed = { ...(ctx.drafts.get(factsKey(ref)) || {}) }; for (const name of Object.keys(changed)) delete typed[name];
      if (Object.keys(typed).length) ctx.drafts.set(factsKey(ref), typed); else ctx.drafts.clear(factsKey(ref));
      after(); take(page); toast(done); await ctx.refresh();
    }, { kept: 'What you found is still here.', onReload: ctx.refresh });
  }

  // from outside -----------------------------------------------------------------------------------
  function firstTab() {
    const best = unsavedRows() && st.shown.includes('sections') ? 'sections'
      : !placed() ? 'bar1' : !measured(facts()) ? 'tempo' : !Number(facts().bars) ? 'last' : 'sections';
    return st.shown.includes(best) ? best : st.shown[0];
  }
  function take(next) {
    song = next; readRows(); regrid(); drawTop(); redraw();
  }
  const el = h('div', { class: 'ear', onkeydown: (event) => {
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName) || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key.toLowerCase() === 't' && st.tab === 'tempo' && !event.repeat) { event.preventDefault(); tap(event.timeStamp); }
    if (event.key === ' ' && event.target.tagName === 'CANVAS') { event.preventDefault(); toggle(); }
  } }, top, h('div', { class: 'ear-stage' }, transport, picture.el), steps, tabs, panel, slot);

  readRows();
  return {
    el,
    /** The card was drawn again: the newest song, and the page that shows it. */
    update(next, nextCtx) {
      ctx = nextCtx;
      const before = JSON.stringify([soundFor(song, st.tab), song.on_click]);
      if (next.version !== song.version || JSON.stringify([soundFor(next, st.tab), next.on_click]) !== before) {
        slot.replaceChildren(); take(next);
        // The same file at another pitch is another copy: fetch it. A sound that went away (a
        // warp that fell behind) is put down: it is not replaced by another.
        const now = soundFor(next, st.tab);
        if (now && st.output && now.path === st.output.path && now.sha256 === st.output.sha256) { if (now.shift !== st.output.shift) again(now); } else if (now || st.output) open(now);
      } else song = next;
    },
    attach() {
      stopped = false; solo(ear); picture.refresh(); paint(true);
      // The switch was flicked while the tools were in no card: they open at the pitch it says.
      if (st.sound && st.output && st.sound.key !== soundAddress(ref, st.output).key) again(st.output);
    },
    /** Which tabs the card around it offers. The first one is where it opens. */
    mode(names) {
      st.shown = names;
      if (st.tab === null) return;               // not started: start() picks
      if (!names.includes(st.tab)) setTab(firstTab()); else drawPanel();
    },
    async start() {
      stopped = false; solo(ear);
      try { st.info = await ctx.api(`${songPath(ref)}/arrangement`); } catch (err) { fill(slot, problem(err)); }
      st.output = theSound(song);
      st.tab = firstTab();
      await open(soundFor(song, st.tab));
      if (st.info.recording || !ofTheRecording()) return;
      // It takes some seconds to hear, so the tools are already open.
      try { st.guess = (await ctx.api(`${songPath(ref)}/bar-one`)).guess ?? null; } catch { return; }
      if (st.guess !== null && !stopped) { retune(); drawTop(); }
    },
    stop() { loading += 1; ear.pause(); stopped = true; job?.destroy(); job = null; },
  };
}
