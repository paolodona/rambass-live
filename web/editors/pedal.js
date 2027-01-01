// The pedal changes of a song: a sheet to play from, and the list behind it, part by part.
import { h, fill, keepFocus } from '../lib/dom.js';
import { button, act, toast, problem, confirmDialog } from '../lib/ui.js';
import { jobWidget } from '../lib/jobs.js';
import { rulerBar } from '../lib/clock.js';
import { songPath } from '../api.js';
import * as bridge from '../lib/bridge.js';
import * as P from './pedal-rules.js';

const draftKey = (ref) => `${ref}.pedal`;

function sheetList(list) {
  return h('ol', { class: 'plain-list pedal-sheet' }, list.map((c) => h('li', {},
    h('span', { class: 'pedal-bar' }, h('span', { class: 'quiet' }, 'Bar '), c.bar),
    h('strong', { class: 'pedal-memory' }, c.memory),
    h('span', { class: 'pedal-what' }, c.name && h('span', {}, c.name), c.part && h('span', { class: 'quiet' }, c.part)))));
}

/** The whole screen, readable from standing height with the phone on the floor. */
function showBig(song, list) {
  const dialog = h('dialog', { class: 'pedal-big', 'aria-labelledby': 'pedal-big-title' },
    h('div', { class: 'ear-head' }, h('h2', { id: 'pedal-big-title' }, song.title), button('Close', { onclick: () => dialog.close() })),
    list.length ? sheetList(list) : h('p', { class: 'lead' }, 'One sound for the whole song.'));
  const leave = () => dialog.close();
  window.addEventListener('hashchange', leave, { once: true });
  dialog.addEventListener('close', () => { window.removeEventListener('hashchange', leave); dialog.remove(); });
  document.body.append(dialog); dialog.showModal();
}

export function pedalEditor(el, piece, song, ctx, data) {
  const { ref, facts } = song; const key = draftKey(ref);
  const draft = ctx.drafts.get(key);
  let rows = draft ? draft.rows : P.toRows(data.changes);
  const moved = draft && !P.sameChanges(draft.base, data.changes);
  const base = data.changes;
  const slot = h('div', { class: 'slot' }); const body = h('div', { class: 'pedal' });
  const unsaved = () => !P.sameChanges(rows, base);
  const keep = () => { if (unsaved()) ctx.drafts.set(key, { base: draft ? draft.base : base, rows }); else ctx.drafts.clear(key); };
  const send = (btn, json, done) => act(btn, slot, async () => {
    await ctx.api(`${songPath(ref)}/pedal`, { method: 'PUT', json: { base_version: song.version, ...json } });
    ctx.drafts.clear(key); toast(done); await ctx.refresh();
  }, { kept: 'Your changes are still here.', onReload: ctx.refresh });
  let paints = [];

  function rowItem(row) {
    const note = h('p', { class: 'field-bad', id: `ped-note-${row.id}` });
    const bar = h('input', { value: Number.isFinite(row.bar) ? rulerBar(row.bar, facts) : '', inputmode: 'numeric', autocomplete: 'off', 'data-focus': `ped-bar-${row.id}`, 'aria-describedby': note.getAttribute('id'),
      // Nothing is drawn again here: the press that left this box may be on its way to a button.
      onchange: () => { row.bar = Number(bar.value) - rulerBar(0, facts); keep(); paint(); } });
    const memory = h('input', { value: row.memory, autocomplete: 'off', autocapitalize: 'characters', maxlength: 6, placeholder: 'U01-1', 'data-focus': `ped-mem-${row.id}`, 'aria-describedby': note.getAttribute('id'),
      oninput: () => { row.memory = memory.value; keep(); paint(); }, onchange: () => { row.memory = memory.value = P.memoryName(memory.value) || memory.value; keep(); paint(); if (pick) pick.value = String(data.sounds.findIndex((s) => s.memory === row.memory)).replace('-1', ''); } });
    const name = h('input', { value: row.name, autocomplete: 'off', maxlength: 60, placeholder: 'Lead, clean, solo', 'data-focus': `ped-name-${row.id}`, oninput: () => { row.name = name.value; keep(); paint(); } });
    const known = data.sounds.findIndex((s) => s.memory === P.memoryName(row.memory));
    const pick = data.sounds.length > 0 && h('select', { 'data-focus': `ped-pick-${row.id}`, onchange: () => {
      const s = data.sounds[Number(pick.value)]; if (!s) { memory.focus(); return; }
      row.memory = memory.value = s.memory; row.name = name.value = s.name; keep(); paint();
    } }, h('option', { value: '' }, 'Another sound'), data.sounds.map((s, i) => h('option', { value: i, selected: i === known }, s.name ? `${s.name} (${s.memory})` : s.memory)));
    paints.push((bad) => {
      note.textContent = tried || row.memory.trim() || bad[row.id]?.startsWith('Choose') === false ? bad[row.id] || '' : '';
      if (note.textContent) memory.setAttribute('aria-invalid', 'true'); else memory.removeAttribute('aria-invalid');
    });
    const field = (label, input, cls) => input && h('label', { class: `ear-num ${cls}` }, label, input);
    return h('li', { class: 'pedal-row' }, field('Bar', bar, 'p-bar'), field('Sound', pick, 'p-pick'), field('On the pedal', memory, 'p-mem'), field('What for', name, 'p-name'),
      !!bridge.code() && button('Try', { class: 'small', 'aria-label': `Try the sound at bar ${bar.value} on the pedal`, 'data-focus': `ped-try-${row.id}`, onclick: async () => {
        const wanted = P.memoryName(row.memory); if (!wanted) { toast('Choose a sound first'); return; }
        try { await bridge.tryOnPedal(wanted); toast(`The pedal is on ${wanted}`); } catch (err) { toast(err.message); }
      } }),
      button('Remove', { class: 'small', 'aria-label': `Remove the change at bar ${bar.value}`, 'data-focus': `ped-del-${row.id}`, onclick: () => { rows = rows.filter((r) => r !== row); keep(); draw(); body.querySelector('button')?.focus(); } }), note);
  }
  let tried = false;
  function add(at) {
    let bar = at; while (rows.some((r) => r.bar === bar)) bar += 1;
    const row = P.newRow(bar); rows.push(row); keep(); draw();
    (body.querySelector(`[data-focus="ped-pick-${row.id}"]`) || body.querySelector(`[data-focus="ped-mem-${row.id}"]`))?.focus();
  }
  function paint() {
    const bad = P.problems(rows, facts);
    for (const fn of paints) fn(bad);
    foot.hidden = !unsaved(); making.hidden = unsaved() || !base.length;
    sheetBox.hidden = unsaved();
  }

  const saveButton = button('Save the pedal changes', { class: 'primary', 'data-focus': 'ped-save', onclick: () => {
    const bad = P.problems(rows, facts); const first = P.inOrder(rows).find((r) => bad[r.id]);
    if (first) { tried = true; paint(); body.querySelector(`[data-focus="ped-mem-${first.id}"]`)?.focus(); return; }
    send(saveButton, { changes: P.toSend(rows) }, 'Pedal changes saved');
  } });
  const foot = h('div', { class: 'ear-foot' }, h('p', {}, 'These changes are not saved yet.'),
    h('div', { class: 'buttons' }, saveButton, button('Undo all my changes', { 'data-focus': 'ped-undo', onclick: () => { ctx.drafts.clear(key); rows = P.toRows(base); tried = false; slot.replaceChildren(); draw(); body.querySelector('button')?.focus(); } })));
  const list = P.sheet(base, song);
  const big = button('Show it big, for the stage', { 'data-focus': 'ped-big', onclick: () => showBig(song, list) });
  const sheetBox = h('div', { class: 'pedal' }, list.length > 0 && [sheetList(list), h('div', { class: 'buttons' }, big)]);
  const file = (piece.outputs || []).some((o) => o.path === 'midi/gx100.mid');
  const making = h('div', {}, base.length > 0 && [
    h('p', { class: 'quiet' }, file && !(piece.warnings || []).length ? 'The file that switches the pedal during the show is made.' : 'The pedal switches by itself during the show, from a file made of this list.'),
    jobWidget({ ref, kind: 'pedal_midi', label: 'Make the pedal changes file', ctx, primary: !file || (piece.warnings || []).length > 0 }).el]);

  /** Where this computer says which Bridge it may use. */
  const pairing = h('div', {});
  function drawPairing() {
    if (bridge.code()) { fill(pairing, h('div', { class: 'buttons' }, button('Forget the pedal on this computer', { class: 'small', onclick: () => { bridge.forget(); drawPairing(); draw(); } }))); return; }
    const box = h('input', { autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Pairing code of the Bridge' });
    fill(pairing, h('details', {}, h('summary', {}, 'Try sounds on the pedal from here'),
      h('p', { class: 'quiet' }, 'With the GX-100 plugged into this computer and the Bridge app running, paste the pairing code from its window.'),
      box, button('Connect', { onclick: () => { if (!box.value.trim()) return; bridge.pair(box.value); drawPairing(); draw(); } })));
  }

  function draw() {
    paints = [];
    const parts = P.bySection(rows, song.sections);
    const sayOn = (c) => { const said = c && [c.memory.trim().toUpperCase(), c.name.trim()].filter(Boolean).join(', '); return said ? `${said} is on` : ''; };
    // Follows what is typed above it, without drawing the fields again under somebody's fingers.
    const head = (section, own, coming) => {
      const said = h('span', { class: 'quiet' });
      paints.push(() => { said.textContent = `bar ${rulerBar(section.bar, facts)}${section.beat > 1 ? ` beat ${Number(section.beat.toFixed(2))}` : ''}${own.some((r) => r.bar === section.bar) ? '' : [', ', sayOn(coming)].filter((x, _, all) => all[1]).join('')}`; });
      return said;
    };
    keepFocus(body, () => fill(body,
      parts.map(({ section, rows: own, coming }) => h('section', { class: `pedal-part${own.length ? '' : ' none'}` },
        h('div', { class: 'pedal-head' }, h('h4', {}, section ? section.name : 'Before the first section'),
          section && head(section, own, coming)),
        section && section.beat > 1 && own.length > 0 && h('p', { class: 'quiet' }, `This part starts in the middle of a bar, and the pedal can only change at the start of one: choose bar ${rulerBar(section.bar, facts)}, a little early, or ${rulerBar(section.bar + 1, facts)}, a little late.`),
        own.length > 0 && h('ol', { class: 'plain-list' }, own.map(rowItem)),
        section && button(own.length ? 'Another change' : 'Choose', { class: 'small', 'aria-label': `${own.length ? 'Another change in' : 'Change the sound in'} ${section.name}`, 'data-focus': `ped-add-${section.bar}-${section.beat}`, onclick: () => add(section.bar) }))),
      !(song.sections || []).length && button('Add a pedal change', { 'data-focus': 'ped-add', onclick: () => add(1) })));
    paint();
  }

  if (data.not_needed && !unsaved()) {
    const back = button('It does need changes', { 'data-focus': 'ped-needed', onclick: () => send(back, { changes: [], not_needed: false }, 'The pedal changes can be listed again') });
    fill(el, h('p', { class: 'lead' }, 'One sound for the whole song: no pedal changes needed.'), h('div', { class: 'buttons' }, back), slot);
    return;
  }
  const none = button('No changes needed for this song', { 'data-focus': 'ped-none', onclick: async () => {
    if ((rows.length || base.length) && !await confirmDialog({ title: 'No pedal changes in this song?', text: 'The changes listed here will be taken out.', yes: 'Take them out', no: 'Keep them' })) return;
    send(none, { changes: [], not_needed: true }, 'Saved: no pedal changes needed');
  } });
  fill(el,
    data.map_problem && h('p', { class: 'notice bad' }, data.map_problem),
    [...new Set(data.changes.map((c) => c.problem).filter(Boolean))].map((p) => h('p', { class: 'notice bad' }, p)),
    moved && h('div', { class: 'notice' }, h('p', {}, `Somebody saved other pedal changes while you were working. Saved now: ${list.map((c) => `bar ${c.bar} ${c.memory}${c.name ? ` (${c.name})` : ''}`).join(', ') || 'none'}. Yours are below; saving replaces the others.`)),
    sheetBox, making,
    h('p', { class: 'quiet' }, 'A sound stays on until the next one.'),
    h('div', { class: 'buttons' }, none), body, foot, slot,
    h('p', { class: 'quiet' }, 'Try the changes on the pedal once before a gig.'), pairing);
  drawPairing(); draw();
}

/** Fill `el` with the editor, once what the band's sounds are is known. */
export function pedalCard(el, piece, song, ctx) {
  const load = async () => {
    if (!el.childNodes.length) fill(el, h('p', { class: 'loading' }, 'Opening the pedal changes'));
    try {
      const data = await ctx.api(`${songPath(song.ref)}/pedal`);
      if (Array.isArray(data?.changes) && el.turn === turn) keepFocus(el, () => pedalEditor(el, piece, song, ctx, data));
    } catch (err) { if (el.turn === turn) fill(el, problem(err), button('Try again', { onclick: load })); }
  };
  const turn = el.turn = (el.turn || 0) + 1;
  return load();
}
