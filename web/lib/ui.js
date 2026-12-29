// Small shared pieces of screen: marks, notices, toast, confirm.
import { h, fill, keepFocus } from './dom.js';
import { STATES, person } from './state.js';

const MARKS = {
  tick: ['M4 12.5 9.5 18 20 6.5'],
  play: ['M8 5.5v13l10-6.5z'],
  again: ['M19 12a7 7 0 1 1-2.5-5.400', 'M19.5 3.5v4.5H15'],
  half: [],
  ring: [],
};

/** The mark for a state. Decorative: whoever draws it also writes the word. */
export function mark(state) {
  const kind = (STATES[state] || STATES.missing).mark;
  const parts = MARKS[kind].map((d) => h('path', { d }));
  if (kind === 'ring') parts.push(h('circle', { cx: 12, cy: 12, r: 7 }));
  if (kind === 'half') {
    parts.push(h('circle', { cx: 12, cy: 12, r: 7 }), h('path', { d: 'M12 5a7 7 0 0 1 0 14z', class: 'solid' }));
  }
  return h('svg', { viewBox: '0 0 24 24', class: `mark ${kind}`, 'aria-hidden': 'true', focusable: 'false' }, parts);
}

export function stateTag(state) {
  return h('span', { class: `tag s-${state}` }, mark(state), (STATES[state] || STATES.missing).word);
}

export function button(label, props = {}) {
  return h('button', { type: 'button', ...props, class: `btn ${props.class || ''}`.trim() }, label);
}

/** Places within one screen, one showing at a time. Deliberately not `.btn`: a tab goes somewhere
 *  and does nothing to the song. `list` is the element with role="tablist"; one tab is reached
 *  with Tab, and the arrows, Home and End move along the others. */
export function tabStrip(list, items, current, pick, prefix) {
  const move = (event, from) => {
    const n = items.length;
    const to = { ArrowLeft: (from + n - 1) % n, ArrowRight: (from + 1) % n, Home: 0, End: n - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault(); event.stopPropagation();
    const key = items[to][0];
    pick(key);
    [...list.querySelectorAll('button')].find((b) => b.getAttribute('data-focus') === `${prefix}-${key}`)?.focus();
  };
  keepFocus(list, () => fill(list, items.map(([key, label], i) => h('button', { type: 'button', class: 'tab', role: 'tab', id: `${prefix}-${key}`, 'data-focus': `${prefix}-${key}`,
    'aria-selected': String(key === current), tabindex: key === current ? '0' : '-1', onclick: () => pick(key), onkeydown: (event) => move(event, i) }, label))));
}

let timer;
export function toast(text) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = text;
  el.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => { el.classList.remove('on'); el.textContent = ''; }, 5000);
}

/** What went wrong, in place. A stale write names who was first and offers a reload. */
export function problem(err, { onReload, kept = '' } = {}) {
  if (err && err.conflict) {
    const who = person(err.author);
    return h('div', { class: 'notice bad', role: 'alert' },
      h('p', {}, `${who ? `${who} saved a newer version first, so yours was not saved.` : err.message} ${kept}`.trim()),
      onReload && button('Show the newer version', { onclick: onReload, 'data-focus': 'reload' }));
  }
  const text = (err && err.name === 'ApiError' && err.message) || 'Something went wrong on this page. Load it again.';
  if (!(err && err.name === 'ApiError')) console.error(err);
  return h('div', { class: 'notice bad', role: 'alert' }, h('p', {}, text));
}

/** Run an action from a button: hold the button, put any problem next to it. */
export async function act(btn, slot, fn, options) {
  if (btn.getAttribute('aria-disabled') === 'true') return false;
  btn.setAttribute('aria-disabled', 'true');
  slot.replaceChildren();
  document.getElementById('toast')?.classList.remove('on');
  try { await fn(); return true; } catch (err) {
    slot.replaceChildren(problem(err, options));
    return false;
  } finally { btn.removeAttribute('aria-disabled'); }
}

export function confirmDialog({ title, text, yes, no = 'Cancel' }) {
  return new Promise((resolve) => {
    const dialog = h('dialog', { class: 'dialog', 'aria-labelledby': 'dialog-title' },
      h('h2', { id: 'dialog-title' }, title), h('p', {}, text),
      h('div', { class: 'buttons' },
        button(yes, { class: 'primary', onclick: () => dialog.close('yes') }),
        button(no, { onclick: () => dialog.close('') })));
    dialog.addEventListener('close', () => { dialog.remove(); resolve(dialog.returnValue === 'yes'); });
    document.body.append(dialog);
    dialog.showModal();
  });
}
