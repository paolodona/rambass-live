// h('p', {class: 'x', onclick: fn}, 'text', node): the only way this site makes elements.
// Strings always become text nodes, so a title, a lyric or a comment can never be markup.

export function h(tag, props = {}, ...children) {
  const el = tag === 'svg' || tag === 'path' || tag === 'circle'
    ? document.createElementNS('http://www.w3.org/2000/svg', tag)
    : document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (/^(inner|outer)HTML$/i.test(name)) throw new Error(`${name} is not allowed`);
    if (name.startsWith('on') && typeof value === 'function') {
      el.addEventListener(name.slice(2), value);
    } else if (name === 'value' || name === 'checked' || name === 'indeterminate') {
      el[name] = value;
    } else {
      el.setAttribute(name, value === true ? '' : String(value));
    }
  }
  add(el, children);
  return el;
}

function add(el, children) {
  for (const child of children) {
    if (Array.isArray(child)) add(el, child);
    else if (child === null || child === undefined || child === false || child === '') continue;
    else el.append(typeof child === 'object' ? child : document.createTextNode(String(child)));
  }
}

export function fill(el, ...children) {
  el.replaceChildren();
  add(el, children);
  return el;
}

/** Rebuild part of a page and leave the keyboard where it was (matched by data-focus). */
export function keepFocus(root, rebuild) {
  const active = document.activeElement;
  const key = active && root.contains(active) ? active.getAttribute('data-focus') : null;
  const caret = key && 'selectionStart' in active ? [active.selectionStart, active.selectionEnd] : null;
  rebuild();
  if (!key) return;
  const again = [...root.querySelectorAll('[data-focus]')]
    .find((el) => el.getAttribute('data-focus') === key);
  if (!again) return;
  again.focus({ preventScroll: true });
  if (caret && caret[0] !== null && again.setSelectionRange) {
    try { again.setSelectionRange(...caret); } catch { /* number inputs have no caret */ }
  }
}
