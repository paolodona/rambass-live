// Every line of the song, in one list that all four views share. Rows are kept and changed in
// place, so tapping stays quick on a phone with two hundred of them.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import * as m from './lyrics-model.js';

const ICONS = {
  play: ['M8 5.5v13l10-6.5z'],
  earlier: ['M11 6 5 12l6 6', 'M19 6l-6 6 6 6'],
  later: ['M13 6l6 6-6 6', 'M5 6l6 6-6 6'],
  split: ['M12 4v16', 'M8 8l-4 4 4 4', 'M16 8l4 4-4 4'],
  join: ['M12 3v7', 'M8 7l4 4 4-4', 'M12 21v-7', 'M8 17l4-4 4 4'],
  add: ['M12 5v14', 'M5 12h14'],
  remove: ['M4 7h16', 'M9 7V4h6v3', 'M6 7l1 13h10l1-13'],
};
const icon = (kind) => h('svg', { viewBox: '0 0 24 24', class: `ly-mark ${kind}`, 'aria-hidden': 'true', focusable: 'false' }, ICONS[kind].map((d) => h('path', { d })));

export function lyricList(app) {
  const el = h('ol', { class: 'ly-list', 'aria-label': 'Lines' });
  const rows = new Map(); let now = null; let handsOff = 0; let focusOn = null;
  for (const name of ['wheel', 'touchmove']) el.addEventListener(name, () => { handsOff = Date.now() + 4000; }, { passive: true });

  function make(c) {
    const time = h('span', { class: 'cue-at' });
    const said = h('p', { class: 'ly-bad' });
    const row = { li: h('li', { class: 'ly-row' }), time, said, kind: '', sig: '' };
    row.li.dataset.id = c.id;
    return row;
  }
  const at = (id) => app.index(id);
  const sizeAll = () => { for (const row of rows.values()) if (row.area) size(row.area); };
  // A column made narrower or wider wraps the words differently, and so does the font arriving.
  if (globalThis.ResizeObserver) new ResizeObserver(sizeAll).observe(el);
  globalThis.document?.fonts?.ready.then(sizeAll);

  function editable(row, id) {
    const area = h('textarea', { rows: 1, lang: 'it', spellcheck: 'true', autocapitalize: 'off', 'data-focus': `ly-line-${id}` });
    area.addEventListener('input', () => { size(area); app.change(app.cues.map((c) => (c.id === id ? { ...c, text: area.value } : c)), `text-${id}`); });
    area.addEventListener('focus', () => { if (app.chosen !== id) app.choose(id); });
    area.addEventListener('blur', () => app.settle());
    area.addEventListener('keydown', (event) => {
      const i = at(id); const here = area.selectionStart; const alone = here === area.selectionEnd;
      if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); if (here >= area.value.trimEnd().length) add(i); else split(i, here); }
      if (event.key === 'Backspace' && alone && here === 0 && i > 0) { event.preventDefault(); join(i - 1); }
      if (event.key === 'Delete' && alone && here === area.value.length && i + 1 < app.cues.length) { event.preventDefault(); join(i); }
      if (event.key === 'ArrowUp' && i > 0 && !area.value.slice(0, here).includes('\n')) { event.preventDefault(); edit(app.cues[i - 1].id); }
      if (event.key === 'ArrowDown' && i + 1 < app.cues.length && !area.value.slice(here).includes('\n')) { event.preventDefault(); edit(app.cues[i + 1].id); }
    });
    row.area = area;
    // Its time can be typed: the way to take a line a long way, into an empty stretch.
    row.field = h('input', { class: 'cue-at ly-when', autocomplete: 'off', placeholder: 'no time', 'data-focus': `ly-when-${id}` });
    row.field.addEventListener('focus', () => { if (app.chosen !== id) app.choose(id); });
    row.field.addEventListener('change', () => retime(at(id), row.field));
    // A press on a button takes the cursor out of the text: remember where it was.
    row.caret = () => (area.selectionStart > 0 && area.selectionStart < area.value.trim().length ? area.selectionStart : m.middle(area.value));
    // Play sits by the time and earlier/later at the end, on every line; the rest come with the pointer.
    const tool = (kind, fn) => {
      let caret = 0;
      return h('button', { type: 'button', class: 'ly-icon', 'data-focus': `ly-${kind}-${id}`,
        onpointerdown: () => { caret = row.caret(); }, onclick: () => fn(at(id), caret) }, icon(kind));
    };
    row.tools = {
      play: tool('play', (k) => app.snd.play(app.cues[k].start / 1000)),
      earlier: tool('earlier', (k) => nudge(k, -100)), later: tool('later', (k) => nudge(k, 100)),
      split: tool('split', (k, caret) => split(k, caret || row.caret())), join: tool('join', join),
      add: tool('add', add), remove: tool('remove', drop),
    };
    row.playAt = h('span', { class: 'ly-play-at' });
    row.more = h('div', { class: 'ly-more' });
    row.nudge = h('div', { class: 'ly-nudge' });
    row.long = h('div', { class: 'ly-long' });
    row.gap = h('p', { class: 'ly-gap' });
    fill(row.li, h('div', { class: 'ly-line' }, row.field, row.playAt, area, row.more, row.nudge), row.long, row.said, row.gap);
  }
  /** Which buttons this line has. Filled only when that changes: a refill takes the keyboard out. */
  function arm(row, c, i, last, on) {
    const { tools } = row; const timed = c.start !== null;
    const says = { play: `Play line ${i + 1}`, earlier: `Move line ${i + 1} a little earlier`, later: `Move line ${i + 1} a little later`,
      split: `Split line ${i + 1}`, join: `Join line ${i + 1} to the next one`, add: `Add a line below line ${i + 1}`, remove: `Remove line ${i + 1}` };
    for (const [kind, el] of Object.entries(tools)) { el.setAttribute('aria-label', says[kind]); el.setAttribute('title', says[kind]); }
    const has = `${timed}|${last}`;
    if (row.field) {
      row.field.readOnly = !timed; row.field.value = timed ? m.stamp(c.start) : '';
      row.field.setAttribute('aria-label', `Line ${i + 1} starts at, minutes:seconds`);
    }
    if (has !== row.has) {
      row.has = has;
      fill(row.playAt, timed && tools.play);
      fill(row.nudge, timed && [tools.earlier, tools.later]);
      fill(row.more, tools.split, !last && tools.join, tools.add, tools.remove);
    }
    const long = on && cutAt(c.text);
    if (long?.at !== row.cut?.at || long?.word !== row.cut?.word) {
      row.cut = long;
      fill(row.long, long && ['Long for the screen. ', button(`Split before “${long.word}”`, { class: 'small', onclick: () => split(at(c.id), long.at) })]);
    }
  }
  function readable(row, id) {
    row.text = h('span', { class: 'cue-text', lang: 'it' });
    row.press = h('button', { type: 'button', class: 'cue', 'data-focus': `ly-line-${id}`, onclick: () => app.press?.(id) }, row.time, row.text);
    row.field = null; row.gap = h('p', { class: 'ly-gap' });
    fill(row.li, row.press, row.said, row.gap);
  }
  function size(area) {
    area.rows = area.value.split('\n').length; area.style.height = '';
    // A long line wraps on a phone; measuring every short one would be slow.
    if (area.value.length > 16 && area.scrollHeight > area.clientHeight) area.style.height = `${area.scrollHeight + 4}px`;
  }

  const split = (i, where) => {
    const id = app.cues[i].id; const next = m.splitAt(app.cues, i, where, app.heard);
    if (next === app.cues) return;
    app.change(next); const second = app.cues[at(id) + 1]; edit(second.id, 0);
    if (second.start !== null) app.hear(second.start);
  };
  const add = (i) => { app.change(m.insertAfter(app.cues, i)); edit(app.cues[i + 1].id, 0); };
  const join = (i) => { const { id, text } = app.cues[i]; app.change(m.joinNext(app.cues, i)); edit(id, text.trim().length); };
  const move = (i, next) => {
    if (next === app.cues) { app.say('There is no room that way: the line beside it is right there. Move that one first.'); return false; }
    app.change(next); app.hear(app.cues[i].start); return true;
  };
  const nudge = (i, by) => move(i, m.slide(app.cues, i, by));
  function retime(i, field) {
    const c = app.cues[i]; const t = m.readStamp(field.value);
    if (t === null) app.say('Write a time like 1:02.35.');
    else if (t !== c.start && move(i, m.moveTo(app.cues, i, t)) && app.cues[i].start !== t) app.say(`${m.stamp(app.cues[i].start)} is as far as it goes before it meets the line beside it.`);
    field.value = m.stamp(app.cues[i].start);
  }
  /** Where a line too long for the wall is best cut: {at, word}, or null. */
  const cutAt = (text) => {
    const parts = m.phrases(text); if (parts.length < 2) return null;
    const spots = [...text.matchAll(/\S+/g)]; const n = parts[0].split(' ').length;
    return spots[n] ? { at: spots[n].index, word: spots[n][0] } : null;
  };
  const drop = (i) => { const next = app.cues[i + 1] || app.cues[i - 1]; app.change(m.remove(app.cues, i)); if (next) edit(next.id); app.say('Line removed. Undo brings it back.'); };

  function paint() {
    const { cues, mode, chosen, cursor, problems } = app;
    const kind = mode === 'words' ? 'edit' : 'read';
    const seen = new Set();
    cues.forEach((c, i) => {
      seen.add(c.id);
      let row = rows.get(c.id);
      if (!row) { row = make(c); rows.set(c.id, row); }
      if (row.kind !== kind) { row.kind = kind; row.sig = ''; row.has = ''; row.cut = null; if (kind === 'edit') editable(row, c.id); else readable(row, c.id); }
      const on = c.id === chosen && mode !== 'tap' && mode !== 'watch'; const due = mode === 'tap' && i === cursor;
      const bad = problems.get(c.id) || [];
      const gap = m.silenceAfter(cues, i); const next = gap ? c.end + gap : 0;
      const sig = JSON.stringify([c.start, c.end, c.text, c.para, on, due, bad, i, i === cues.length - 1, gap]);
      if (sig === row.sig) return;
      row.sig = sig;
      row.time.textContent = c.start === null ? 'no time' : m.stamp(c.start);
      row.li.className = `ly-row${on ? ' on' : ''}${due ? ' due' : ''}${c.start === null ? ' waits' : ''}${c.para ? ' para' : ''}${bad.length ? ' wrong' : ''}${c.id === now ? ' now' : ''}`;
      fill(row.said, bad.join(' '));
      if (kind === 'edit') {
        if (row.area.value !== c.text) row.area.value = c.text;
        size(row.area);
        row.area.setAttribute('aria-label', `Line ${i + 1}`);
        arm(row, c, i, i === cues.length - 1, on);
        fill(row.gap, gap > 0 && `${(gap / 1000).toFixed(1)} s with no words, until ${m.stamp(next)}`);
      } else {
        fill(row.gap, gap > 0 && `${(gap / 1000).toFixed(1)} s with no words`);
        row.text.textContent = c.text || '(no words)';
        row.press.setAttribute('aria-current', on || due ? 'true' : 'false');
        row.press.setAttribute('aria-label', `Line ${i + 1}, ${c.text || 'no words'}, ${c.start === null ? 'no time yet' : m.stamp(c.start)}${due ? ', next to tap' : ''}`);
      }
    });
    for (const [id, row] of rows) if (!seen.has(id)) { row.li.remove(); rows.delete(id); }
    // Only what is out of place moves: moving a row takes the keyboard out of it.
    cues.forEach((c, i) => { const { li } = rows.get(c.id); if (el.children[i] !== li) el.insertBefore(li, el.children[i] || null); });
    if (kind === 'edit' && !el.dataset.sized) requestAnimationFrame(sizeAll);
    el.dataset.sized = kind === 'edit' ? '1' : '';
    if (focusOn) {
      const row = rows.get(focusOn.id); const { caret } = focusOn; focusOn = null;
      if (row?.area) { row.area.focus({ preventScroll: true }); if (caret !== undefined) row.area.setSelectionRange(caret, caret); requestAnimationFrame(() => row.li.scrollIntoView?.({ block: 'nearest' })); }
    }
  }
  function edit(id, caret) { focusOn = { id, caret }; app.choose(id); }

  function show(i, block = 'center') {
    const row = rows.get(app.cues[i]?.id);
    if (!row) return;
    const top = row.li.offsetTop; const tall = row.li.offsetHeight;
    if (block === 'nearest' && top >= el.scrollTop && top + tall <= el.scrollTop + el.clientHeight) return;
    el.scrollTop = top - el.clientHeight / 2 + tall / 2;
  }
  /** Light the line that is sung at `ms`, and keep it in sight. */
  function follow(ms) {
    const c = app.cues.findLast((x) => x.start !== null && x.start <= ms);
    const id = c && ms < (c.end ?? c.start + 4000) ? c.id : null;
    if (id === now) return;
    rows.get(now)?.li.classList.remove('now');
    now = id;
    if (id === null) return;
    rows.get(id)?.li.classList.add('now');
    if (app.mode !== 'tap' && app.mode !== 'words' && Date.now() > handsOff) show(at(id), app.mode === 'adjust' ? 'nearest' : 'center');
  }
  return { el, paint, show, follow, edit };
}
