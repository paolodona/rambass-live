// Tempo, length, count-in, key: everything else is placed against these.
import { h, fill, keepFocus } from '../lib/dom.js';
import { button, act, toast } from '../lib/ui.js';
import { toForm, check, changes, FIELDS } from '../lib/facts.js';
import { plural } from '../lib/state.js';
import { rulerBar } from '../lib/clock.js';
import { songPath } from '../api.js';
import { byEar, sectionsKey } from '../editors/arrangement.js';
import { consequences } from '../editors/arrangement-rules.js';
import { recordingUpload } from '../lib/recording.js';

const LABELS = {
  bpm: ['Tempo (BPM)', 'As exact as you can: 1% off is three seconds over a song.'],
  time_signature: ['Time signature', ''],
  bars: ['Bars the band plays', 'Count from the first bar to where the band stops, without the count-in.'],
  count_in_bars: ['Count-in bars', ''],
  key: ['Key', ''],
  notes: ['Notes', ''],
};
const draftKey = (song) => `${song.ref}.facts`;
const boxes = new WeakMap();   // card body -> its parts
let tools = null;              // {ref, view}: the by-ear tools of the song they were opened for last

/** The form is drawn again whenever something changed; the tools under it are only told, so the
 *  sound goes on. */
export function render(el, piece, song, ctx) {
  let box = boxes.get(el);
  if (!box || el.childNodes[0] !== box.form) {
    box = { form: h('div', { class: 'facts-box' }), rec: h('div', { class: 'rec-box' }), ear: h('div', { class: 'ear-box' }) };
    boxes.set(el, box);
    fill(el, box.form, box.rec, box.ear);
  }
  renderForm(box.form, song, ctx);
  renderRecording(box.rec, song, ctx);
  renderTools(box.ear, song, ctx);
}

function renderRecording(el, song, ctx) {
  const to = song.recording;
  keepFocus(el, () => fill(el, to && [h('h3', {}, 'Original recording'),
    h('p', { class: 'quiet' }, to.base_version ? `${to.path.split('/').pop()} is here. The words, the bars and the drums are worked out from it.`
      : 'Not here yet. With it the words can be timed, the bars found by ear and the drums taken from it.'),
    recordingUpload(el, song, ctx)]));
}

function renderTools(el, song, ctx) {
  const open = tools && tools.ref === song.ref;
  if (open) tools.song = song;      // what Close goes back to: this drawing's own may be an old one
  if (open && el.contains(tools.view.el)) { tools.view.update(song, ctx); return; }
  const show = async () => {
    const start = !tools || tools.ref !== song.ref;
    if (start) { tools?.view.stop(); tools = { ref: song.ref, song, view: byEar(song, ctx) }; } else tools.view.update(song, ctx);
    fill(el, h('div', { class: 'ear-head' }, h('h3', { tabindex: -1 }, 'Work it out by ear'),
      button('Close', { class: 'small', 'data-focus': 'ear-close', onclick: () => {
        const now = tools.song; tools.view.stop(); tools = null; renderTools(el, now, ctx); el.querySelector('button')?.focus();
      } })), tools.view.el);
    if (start) await tools.view.start(); else tools.view.attach();
  };
  if (open) { show(); return; }
  fill(el, ctx.drafts.get(sectionsKey(song.ref)) && h('p', { class: 'notice' }, 'You have changes to the sections that are not saved yet. They are in here.'),
    button('Work it out by ear', { 'data-focus': 'ear-open', onclick: () => { show(); el.querySelector('h3')?.focus(); } }),
    h('p', { class: 'quiet' }, 'Tap the tempo, check it with a click, mark where the band starts and stops, and place the sections.'));
}

function renderForm(el, song, ctx) {
  const saved = toForm(song.facts);
  const draft = ctx.drafts.get(draftKey(song)) || {};
  const form = { ...saved, ...draft };
  const slot = h('div', { class: 'slot' });
  const inputs = {};
  const save = button('Save facts', { type: 'submit', class: 'primary', 'data-focus': 'facts-save' });
  const discard = button('Undo my changes', { 'data-focus': 'facts-discard', onclick: () => {
    ctx.drafts.clear(draftKey(song));
    renderForm(el, song, ctx);
    inputsFocus(el);
  } });
  const buttons = h('div', { class: 'buttons' }, save, discard);
  const costs = h('div', { class: 'costs', role: 'status' });
  const changed = () => Object.keys(changes(form, song.facts)).length > 0;
  let said = '';
  const paint = () => {
    buttons.hidden = !changed();
    // Said before anybody saves. A value that is still being typed says nothing.
    const now = changes(form, song.facts); const wrong = check(form);
    const list = consequences(song, Object.fromEntries(Object.entries(now).filter(([name]) => !wrong[name])));
    if (said === list.join()) return;
    said = list.join();
    fill(costs, list.length > 0 && h('div', { class: 'notice' }, h('p', {}, 'If you save this:'), h('ul', {}, list.map((s) => h('li', {}, s)))));
  };

  const field = (name) => {
    const [label, hint] = LABELS[name];
    const id = `fact-${name}`;
    const numeric = { bpm: 'decimal', bars: 'numeric', count_in_bars: 'numeric' }[name];
    const input = h(name === 'notes' ? 'textarea' : 'input', {
      id, value: form[name], inputmode: numeric, autocomplete: 'off', rows: name === 'notes' ? 4 : undefined,
      'data-focus': id, 'aria-describedby': `${id}-hint ${id}-bad`,
      oninput: () => {
        form[name] = input.value;
        const mine = Object.fromEntries(FIELDS.filter((f) => form[f] !== saved[f]).map((f) => [f, form[f]]));
        if (Object.keys(mine).length) ctx.drafts.set(draftKey(song), mine); else ctx.drafts.clear(draftKey(song));
        paint();
      },
    });
    inputs[name] = input;
    const other = name in draft && draft[name] !== saved[name] && saved[name]
      ? `Saved now: ${saved[name].length > 60 ? `${saved[name].slice(0, 60)}...` : saved[name]}` : '';
    return h('div', { class: `field f-${name}` }, h('label', { for: id }, label), input,
      h('p', { class: 'quiet', id: `${id}-hint` }, [hint, other].filter(Boolean).join(' ')),
      h('p', { class: 'field-bad', id: `${id}-bad` }));
  };

  const formEl = h('form', { class: 'facts', novalidate: true, onsubmit: async (event) => {
    event.preventDefault();
    const bad = check(form);
    // A fact nobody touched does not stop somebody saving another one.
    const touched = changes(form, song.facts);
    let first = null;
    for (const name of FIELDS) {
      const text = name in touched ? bad[name] || '' : '';
      el.querySelector(`#fact-${name}-bad`).textContent = text;
      if (text) inputs[name].setAttribute('aria-invalid', 'true'); else inputs[name].removeAttribute('aria-invalid');
      if (text && !first) first = inputs[name];
    }
    if (first) { first.focus(); return; }
    await act(save, slot, async () => {
      await ctx.api(`${songPath(song.ref)}/facts`, { method: 'PATCH', json: { base_version: song.version, ...touched } });
      ctx.drafts.clear(draftKey(song));
      toast('Facts saved');
      await ctx.refresh();
    }, { kept: 'What you typed is still here.', onReload: ctx.refresh });
  } }, FIELDS.map(field), costs, buttons, slot);

  const sections = song.sections || [];
  keepFocus(el, () => fill(el, formEl, sections.length > 0 && h('details', { class: 'sections' },
    h('summary', {}, plural(sections.length, 'section')),
    h('div', { class: 'scroll' }, h('table', {},
      h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Section'), h('th', { scope: 'col' }, 'Reaper bar'))),
      h('tbody', {}, sections.map((s) => h('tr', {}, h('th', { scope: 'row' }, s.name),
        h('td', {}, `${rulerBar(s.bar, song.facts)}${Number(s.beat) > 1 ? ` beat ${Number(Number(s.beat).toFixed(2))}` : ''}`)))))))));
  paint();
}

function inputsFocus(el) { el.querySelector('input')?.focus(); }

export function action(piece) {
  if (!['missing', 'in_progress'].includes(piece.state)) return null;
  return { label: 'Fill in the facts', run: (el) => {
    const empty = [...el.querySelectorAll('input')].find((i) => !i.value) || el.querySelector('input');
    empty?.focus();
    empty?.scrollIntoView({ block: 'center' });
  } };
}
