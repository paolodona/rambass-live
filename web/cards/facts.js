// Tempo, length, count-in, key: everything else is placed against these.
import { h, fill, keepFocus } from '../lib/dom.js';
import { button, act, toast } from '../lib/ui.js';
import { toForm, check, changes, FIELDS } from '../lib/facts.js';
import { plural } from '../lib/state.js';
import { rulerBar } from '../lib/clock.js';
import { songPath } from '../api.js';

const LABELS = {
  bpm: ['Tempo (BPM)', 'As exact as you can: 1% off is three seconds over a song.'],
  time_signature: ['Time signature', ''],
  bars: ['Bars the band plays', 'Count from the first bar to where the band stops, without the count-in.'],
  count_in_bars: ['Count-in bars', ''],
  key: ['Key', ''],
  notes: ['Notes', ''],
};
const draftKey = (song) => `${song.ref}.facts`;

export function render(el, piece, song, ctx) {
  const saved = toForm(song.facts);
  const draft = ctx.drafts.get(draftKey(song)) || {};
  const form = { ...saved, ...draft };
  const slot = h('div', { class: 'slot' });
  const inputs = {};
  const save = button('Save facts', { type: 'submit', class: 'primary', 'data-focus': 'facts-save' });
  const discard = button('Undo my changes', { 'data-focus': 'facts-discard', onclick: () => {
    ctx.drafts.clear(draftKey(song));
    render(el, piece, song, ctx);
    inputsFocus(el);
  } });
  const buttons = h('div', { class: 'buttons' }, save, discard);
  const changed = () => Object.keys(changes(form, song.facts)).length > 0;
  const paint = () => { buttons.hidden = !changed(); };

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
  } }, FIELDS.map(field), buttons, slot);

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
