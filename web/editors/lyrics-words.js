// Words: put them in, and cut them into short phrases. Pasted, from a file, or from a draft.
import { h, fill } from '../lib/dom.js';
import { button, problem } from '../lib/ui.js';
import { plural } from '../lib/state.js';
import { songPath } from '../api.js';
import { jobWidget } from '../lib/jobs.js';
import { rulerBar } from '../lib/clock.js';
import * as m from './lyrics-model.js';

const NAMES = { 'lyrics.md': 'the lyrics written in bars' };

/** The text of a file, also when an old program saved it with Windows letters. */
export function decode(buffer) {
  try { return new TextDecoder('utf-8', { fatal: true }).decode(buffer); } catch { return new TextDecoder('windows-1252').decode(buffer); }
}

export function wordsPane(app) {
  const el = h('div', { class: 'ly-words' });
  const pasteKey = `${app.song.ref}.lyrics.paste`;
  const { drafts } = app.ctx;
  let adding = !app.cues.length; let file = null; let drawn = '';
  app.press = null;

  function draw() {
    const long = app.cues.filter((c) => m.phrases(c.text).length > 1).length;
    const key = JSON.stringify([adding, app.cues.length, app.cues.some((c) => c.start === null), long, app.canUndo, file && file.name]);
    if (key === drawn) return;                    // typing in a line must not redraw what is next to it
    drawn = key;
    if (!app.cues.length) adding = true;
    fill(el, app.cues.length > 0 && tools(long), adding && start());
  }

  function tools(long) {
    return h('div', { class: 'ly-block' },
      h('p', {}, `${plural(app.cues.length, 'line')}. Two to five words each reads best. `, h('span', { class: 'quiet ly-wide' }, 'Enter cuts a line at the cursor, Backspace at its start joins it to the one before.')),
      h('div', { class: 'buttons' },
        long > 0 && button(`Cut ${plural(long, 'long line')} into phrases`, { 'data-focus': 'ly-shorten', onclick: () => { const n = app.cues.length; app.change(m.shorten(app.cues)); app.say(`${n} lines became ${app.cues.length}.`); } }),
        button('Undo', { 'aria-disabled': app.canUndo ? undefined : 'true', onclick: () => app.undo() }),
        !adding && button('Other words or a file', { onclick: () => { adding = true; draw(); el.querySelector('textarea')?.focus(); } }),
        app.cues.some((c) => c.start === null) ? button('Next: tap the times', { class: app.sounds.length ? 'primary' : '', onclick: () => app.go('tap') })
          : button('Next: check the times', { onclick: () => app.go('adjust') })));
  }

  function start() {
    const slot = h('div', { class: 'slot' });
    const text = h('textarea', { id: 'ly-paste', rows: 7, lang: 'it', spellcheck: 'true', value: drafts.get(pasteKey) || '', oninput: () => (text.value ? drafts.set(pasteKey, text.value) : drafts.clear(pasteKey)) });
    const whole = h('input', { type: 'checkbox' });
    const read = () => {
      const { cues, left } = m.fromWords(text.value, { split: !whole.checked });
      if (!cues.length) { app.say('Paste the words first.'); text.focus(); return null; }
      return { cues, left };
    };
    const done = ({ cues, left }) => {
      adding = false; drafts.clear(pasteKey); draw();
      app.say(`${plural(cues.length, 'line')}.${left.length ? ` Left out as headings or chords: ${left.slice(0, 6).join(', ')}${left.length > 6 ? ' and more' : ''}.` : ''}`);
    };
    const use = async () => { const got = read(); if (got && await app.start(got.cues)) done(got); };
    const append = () => { const got = read(); if (got) { app.change([...app.cues, ...got.cues.map((c, i) => (i ? c : { ...c, para: true }))]); done(got); } };
    const pick = h('input', { type: 'file', id: 'ly-file', accept: '.srt,.vtt,.lrc,.txt', onchange: () => pick.files[0] && open(pick.files[0], slot, text) });
    const { sources } = app.data;
    // A draft nobody has used yet is the shortest way: before the empty box, not under it.
    const draft = app.cues.length ? null : sources.find((x) => x.clock === 'recording' && !x.broken);
    return h('div', { class: 'ly-block' },
      draft && source(draft),
      app.cues.length > 0 && h('h3', {}, 'Other words'),
      h('label', { for: 'ly-paste' }, draft ? 'Or paste the words, one sung line on each line' : 'Paste the words, one sung line on each line'), text,
      h('label', { class: 'ly-check' }, whole, 'Keep my lines as they are'),
      h('div', { class: 'buttons' }, button(app.cues.length ? 'Replace the lines' : 'Make lines of it', { class: 'primary', onclick: use }), app.cues.length > 0 && button('Add at the end', { onclick: append }), app.cues.length > 0 && button('Never mind', { onclick: () => { adding = false; draw(); } })),
      h('label', { class: 'file-label', for: 'ly-file' }, 'Or open a file with times or words (.srt, .vtt, .lrc, .txt)', pick), slot,
      file && clockChoice(slot),
      sources.filter((x) => x !== draft).map(source), draftJob());
  }

  async function open(chosen, slot, text) {
    fill(slot);
    try {
      if (chosen.size > 200 * 1024) { fill(slot, h('p', { class: 'notice bad' }, 'This file is too big to be lyrics.')); return; }
      const words = decode(await chosen.arrayBuffer());
      if (/\.txt$/i.test(chosen.name)) { text.value = words; drafts.set(pasteKey, words); text.focus(); return; }
      const got = await app.ctx.api(`${songPath(app.song.ref)}/lyrics/import`, { method: 'POST', json: { name: chosen.name, text: words } });
      file = { name: chosen.name, cues: got.cues }; draw();
      el.querySelector('.ly-file input')?.focus();
    } catch (err) { fill(slot, problem(err)); }
  }
  /** A file does not say what its times were measured from, and getting it wrong moves every line. */
  function clockChoice() {
    const recording = app.sounds.find((s) => s.clock === 'recording');
    const kinds = [['show', 'The first click of the count-in (a file made for our show)', (s) => s],
      ['base', 'The start of the backing track, after the count-in', (s) => s + app.data.count_in],
      ['recording', 'The start of the original recording', toShow()]];
    let kind = 'show';
    return h('fieldset', { class: 'ly-file' }, h('legend', {}, `${file.name}: ${plural(file.cues.length, 'line')}. Zero in this file is:`),
      kinds.map(([key, label]) => h('label', { class: 'ly-check' }, h('input', { type: 'radio', name: 'ly-zero', checked: key === kind, onchange: () => { kind = key; } }), label)),
      h('p', { class: 'quiet' }, 'Not sure? Take the first one and listen under Watch. All the lines can be moved together later.'),
      h('div', { class: 'buttons' }, button('Use these lines', { class: 'primary', onclick: async () => {
        const from = kind === 'recording' && recording ? on(recording) : null;
        if (!await app.start(m.fromServer(file.cues, kinds.find((k) => k[0] === kind)[2]), { from })) return;
        file = null; adding = false; draw(); app.go('watch');
      } }), button('Cancel', { onclick: () => { file = null; draw(); } })));
  }
  const on = (item) => ({ path: item.path, bar1: app.isMeasured() ? null : app.bar1(), count_in: app.data.count_in });
  const toShow = () => m.clockMap(app.pairs({ clock: 'recording' })).toShow;

  function source(s) {
    if (s.broken) return h('p', { class: 'notice' }, s.broken);
    const draft = s.clock === 'recording'; const name = draft ? 'the draft' : NAMES[s.path] || s.path;
    const first = s.cues[0];
    const where = first.bar ? ` The first is at bar ${rulerBar(first.bar, app.song.facts)}${first.beat > 1 ? ` beat ${first.beat}` : ''} on the Reaper ruler.` : '';
    return h('div', { class: 'ly-source' }, h('p', {}, h('b', {}, `There is ${draft ? 'a draft' : name}`), `, ${plural(s.cues.length, 'line')}. `,
      draft ? 'A computer wrote it from the singing: the words and the times need checking.' : first.bar ? `They can be turned into timed lines.${where}` : 'It can be used as it is.'),
    h('p', { class: 'quiet ly-quote', lang: 'it' }, s.cues.slice(0, 3).map((c) => c.text.replace(/\n/g, ' ')).join(' / ')),
    button(`Start from ${name}`, { onclick: async () => {
      const rec = app.sounds.find((x) => x.clock === 'recording');
      if (!await app.start(m.fromServer(s.cues, draft ? toShow() : (t) => t), { from: draft && rec ? on(rec) : null })) return;
      if (draft && rec) app.listen(rec);
      adding = false; draw(); app.say(draft ? 'Correct the words, then check the times.' : 'Turned into timed lines. Check them, then save.');
    } }));
  }
  let job = null;
  function draftJob() {
    if (app.data.sources.some((s) => s.clock === 'recording') || !app.sounds.some((s) => s.clock === 'recording')) return null;
    job ||= jobWidget({ ref: app.song.ref, kind: 'lyrics_draft', label: 'Let the computer write a draft', primary: false, ctx: app.ctx, onDone: async () => {
      const next = await app.ctx.api(`${songPath(app.song.ref)}/lyrics`);
      app.data.sources = next.sources; drawn = ''; draw(); app.say('The draft is here.');
    } });
    return h('div', { class: 'ly-source' }, h('p', {}, 'No words to paste? The computer can listen to the singing and write a first draft.'), job.el);
  }
  return { el, draw, stop: () => job?.destroy() };
}
