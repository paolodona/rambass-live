// Tempo, length, count-in, key: everything else is placed against these.
import { h, fill, keepFocus } from '../lib/dom.js';
import { button, act, toast } from '../lib/ui.js';
import { toForm, check, changes, sounds, tuningName, FIELDS, TUNINGS, PLACEMENTS } from '../lib/facts.js';
import { plural } from '../lib/state.js';
import { rulerBar } from '../lib/clock.js';
import { songPath } from '../api.js';
import { sectionsKey } from '../editors/arrangement.js';
import { lend, hush, newestSong } from '../editors/ear-room.js';
import { consequences } from '../editors/arrangement-rules.js';
import { recordingUpload } from '../lib/recording.js';

const LABELS = {
  bpm: ['Tempo (BPM)', 'As exact as you can: 1% off is three seconds over a song.'],
  time_signature: ['Time signature', ''],
  bars: ['Bars the band plays', 'Count from the first bar to where the band stops, without the count-in.'],
  count_in_bars: ['Count-in bars', ''],
  key: ['Key', 'As you play it: the shapes on the guitar.'],
  tuning: ['Tuning at the gig', ''],
  recording_key: ['Key the album recording sounds in', 'What you hear on the record, for example C#m. With the key above it says how far the recording is moved to sound like the gig. Empty: the tunings say it.'],
  recording_tuning: ['Tuning of the album recording', 'The recording is shifted by the difference, so it sounds like the gig.'],
  drum_placement: ['How the new drums go on the click', 'By the beats found in the recording, the new part lines up with the stretched original beat for beat. Keep the transcription\'s own reading only for a part that was reviewed on it. A change places the drums again straight away, with nothing listened to again; a part changed by hand is left alone.'],
  notes: ['Notes', ''],
};
/** Songs whose drums are finished already have nothing to place. */
const placed = (song) => !['backing-track', 'a-cappella'].includes(song.origin);
const draftKey = (song) => `${song.ref}.facts`;
const boxes = new WeakMap();   // card body -> its parts
let openFor = null;            // the song whose by-ear tools are open in this card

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

/** The card went out of sight: the by-ear tools stop playing, and keep their place. */
export const leave = hush;
/** The tools are shared with Sections, so they are fetched back each time this is shown. */
export const again = true;

function renderRecording(el, song, ctx) {
  const to = song.recording;
  keepFocus(el, () => fill(el, to && [h('h3', {}, 'Original recording'),
    h('p', { class: 'quiet' }, to.base_version ? `${to.path.split('/').pop()} is here. The words, the bars and the drums are worked out from it.`
      : 'Not here yet. With it the words can be timed, the bars found by ear and the drums taken from it.'),
    recordingUpload(el, song, ctx)]));
}

function renderTools(el, song, ctx) {
  const show = () => {
    const stage = h('div', {});
    fill(el, h('div', { class: 'ear-head' }, h('h3', { tabindex: -1 }, 'Work it out by ear'),
      button('Close', { class: 'small', 'data-focus': 'ear-close', onclick: () => {
        const now = newestSong() || song; hush(); openFor = null; renderTools(el, now, ctx); el.querySelector('button')?.focus();
      } })), stage);
    return lend(stage, song, ctx, ['tempo', 'bar1', 'last']);
  };
  if (openFor === song.ref) { show(); return; }
  fill(el, ctx.drafts.get(sectionsKey(song.ref)) && h('p', { class: 'notice' }, 'You have changes to the sections that are not saved yet. They are under Sections.'),
    button('Work it out by ear', { 'data-focus': 'ear-open', onclick: () => { openFor = song.ref; show(); el.querySelector('h3')?.focus(); } }),
    h('p', { class: 'quiet' }, 'Tap the tempo, check it with a click, and mark where the band starts and stops.'));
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
  const heardLine = h('p', { class: 'quiet', role: 'status' });
  let said = '';
  const paint = () => {
    buttons.hidden = !changed();
    // Said before anybody saves. A value that is still being typed says nothing.
    const now = changes(form, song.facts); const wrong = check(form);
    const list = consequences(song, Object.fromEntries(Object.entries(now).filter(([name]) => !wrong[name])));
    const heard = sounds(form.key, form.tuning);
    heardLine.textContent = heard ? `Sounds in ${heard}.` : '';
    if (said === list.join()) return;
    said = list.join();
    fill(costs, list.length > 0 && h('div', { class: 'notice' }, h('p', {}, 'If you save this:'), h('ul', {}, list.map((s) => h('li', {}, s)))));
  };

  const field = (name) => {
    const [label, hint] = LABELS[name];
    const id = `fact-${name}`;
    const numeric = { bpm: 'decimal', bars: 'numeric', count_in_bars: 'numeric' }[name];
    // A value written by hand in the file is offered too, so opening the form does not change it.
    const isTuning = name === 'tuning' || name === 'recording_tuning';
    const known = name === 'recording_tuning' ? [['', 'Not known'], ...TUNINGS] : TUNINGS;
    const options = name === 'drum_placement' ? PLACEMENTS : isTuning && (known.some(([v]) => v === saved[name]) ? known
      : [...known, [saved[name], tuningName(saved[name])]]);
    const input = h(options ? 'select' : name === 'notes' ? 'textarea' : 'input', {
      id, value: options ? undefined : form[name], inputmode: numeric, autocomplete: 'off', rows: name === 'notes' ? 4 : undefined,
      'data-focus': id, 'aria-describedby': `${id}-hint ${id}-bad`,
      oninput: () => {
        form[name] = input.value;
        const mine = Object.fromEntries(FIELDS.filter((f) => form[f] !== saved[f]).map((f) => [f, form[f]]));
        if (Object.keys(mine).length) ctx.drafts.set(draftKey(song), mine); else ctx.drafts.clear(draftKey(song));
        paint();
      },
    }, options && options.map(([value, text]) => h('option', { value }, text)));
    if (options) input.value = form[name];    // only holds once the options are there
    inputs[name] = input;
    const was = options ? options.find(([v]) => v === saved[name])[1] : saved[name];
    const other = name in draft && draft[name] !== saved[name] && saved[name]
      ? `Saved now: ${was.length > 60 ? `${was.slice(0, 60)}...` : was}` : '';
    return h('div', { class: `field f-${name}`, hidden: name === 'drum_placement' && !placed(song) }, h('label', { for: id }, label), input,
      h('p', { class: 'quiet', id: `${id}-hint` }, [hint, other].filter(Boolean).join(' ')),
      name === 'tuning' && heardLine,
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
