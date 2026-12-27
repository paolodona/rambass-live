// Every line of the song, in one list that all four views share. Rows are kept and changed in
// place, so tapping stays quick on a phone with two hundred of them.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import * as m from './lyrics-model.js';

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
    // A press on a button takes the cursor out of the text: remember where it was.
    row.caret = () => (area.selectionStart > 0 && area.selectionStart < area.value.trim().length ? area.selectionStart : m.middle(area.value));
    row.tools = h('div', { class: 'buttons ly-tools' });
    fill(row.li, h('div', { class: 'ly-line' }, row.time, area), row.tools, row.said);
  }
  function readable(row, id) {
    row.text = h('span', { class: 'cue-text', lang: 'it' });
    row.press = h('button', { type: 'button', class: 'cue', 'data-focus': `ly-line-${id}`, onclick: () => app.press?.(id) }, row.time, row.text);
    fill(row.li, row.press, row.said);
  }
  function size(area) {
    area.rows = area.value.split('\n').length; area.style.height = '';
    // A long line wraps on a phone; measuring every short one would be slow.
    if (area.value.length > 28 && area.scrollHeight > area.clientHeight) area.style.height = `${area.scrollHeight + 4}px`;
  }

  const split = (i, where) => {
    const id = app.cues[i].id; const next = m.splitAt(app.cues, i, where, app.heard);
    if (next === app.cues) return;
    app.change(next); const second = app.cues[at(id) + 1]; edit(second.id, 0);
    if (second.start !== null) app.hear(second.start);
  };
  const add = (i) => { app.change(m.insertAfter(app.cues, i)); edit(app.cues[i + 1].id, 0); };
  const join = (i) => { const { id, text } = app.cues[i]; app.change(m.joinNext(app.cues, i)); edit(id, text.trim().length); };
  const nudge = (i, by) => { app.change(m.setEdge(app.cues, i, 'start', app.cues[i].start + by)); app.hear(app.cues[i].start); };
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
      if (row.kind !== kind) { row.kind = kind; row.sig = ''; if (kind === 'edit') editable(row, c.id); else readable(row, c.id); }
      const on = c.id === chosen && mode !== 'tap' && mode !== 'watch'; const due = mode === 'tap' && i === cursor;
      const bad = problems.get(c.id) || [];
      const sig = JSON.stringify([c.start, c.end, c.text, c.para, on, due, bad, i === cues.length - 1]);
      if (sig === row.sig) return;
      row.sig = sig;
      row.time.textContent = c.start === null ? 'no time' : m.stamp(c.start);
      row.li.className = `ly-row${on ? ' on' : ''}${due ? ' due' : ''}${c.start === null ? ' waits' : ''}${c.para ? ' para' : ''}${bad.length ? ' wrong' : ''}${c.id === now ? ' now' : ''}`;
      fill(row.said, bad.join(' '));
      if (kind === 'edit') {
        if (row.area.value !== c.text) row.area.value = c.text;
        size(row.area);
        row.area.setAttribute('aria-label', `Line ${i + 1}`);
        const long = on && cutAt(c.text); const open = on && `${c.start !== null}|${long?.at}`;
        if (open !== row.open) {
          row.open = open; let caret = 0;
          const tool = (label, says, fn) => button(label, { class: 'small', 'aria-label': `${says} line ${i + 1}`, onpointerdown: () => { caret = row.caret(); }, onclick: () => fn(at(c.id)) });
          fill(row.tools, on && [tool('Split', 'Split', (k) => split(k, caret || row.caret())), i < cues.length - 1 && tool('Join next', 'Join the next one to', join),
            c.start !== null && [tool('Play', 'Play', (k) => app.snd.play(app.cues[k].start / 1000)), tool('Earlier', 'Start a little earlier:', (k) => nudge(k, -100)), tool('Later', 'Start a little later:', (k) => nudge(k, 100))],
            tool('Add', 'Add a line below', add), tool('Remove', 'Remove', drop),
            long && h('p', { class: 'ly-long' }, 'Long for the screen. ', tool(`Split before “${long.word}”`, 'Split', (k) => split(k, long.at)))]);
        }
      } else {
        row.text.textContent = c.text || '(no words)';
        row.press.setAttribute('aria-current', on || due ? 'true' : 'false');
        row.press.setAttribute('aria-label', `Line ${i + 1}, ${c.text || 'no words'}, ${c.start === null ? 'no time yet' : m.stamp(c.start)}${due ? ', next to tap' : ''}`);
      }
    });
    for (const [id, row] of rows) if (!seen.has(id)) { row.li.remove(); rows.delete(id); }
    // Only what is out of place moves: moving a row takes the keyboard out of it.
    cues.forEach((c, i) => { const { li } = rows.get(c.id); if (el.children[i] !== li) el.insertBefore(li, el.children[i] || null); });
    if (kind === 'edit' && !el.dataset.sized) requestAnimationFrame(() => { for (const row of rows.values()) if (row.area) size(row.area); });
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
