// Just enough document for h() and the card modules to run in node. Not a browser.
class Node {
  constructor(tag) { this.tag = tag; this.childNodes = []; this.attrs = {}; this.listeners = {}; this.dataset = {}; this.style = {}; this.isConnected = true; this.className = ''; }
  get children() { return this.childNodes.filter((n) => n.tag); }
  get classList() { return { add() {}, remove() {}, toggle() {} }; }
  setAttribute(k, v) { this.attrs[k] = v; } getAttribute(k) { return this.attrs[k] ?? null; } removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(k, fn) { (this.listeners[k] ||= []).push(fn); }
  append(...n) { this.childNodes.push(...n); } prepend(...n) { this.childNodes.unshift(...n); }
  replaceChildren(...n) { this.childNodes = n; }
  insertBefore(n, at) { const i = this.childNodes.indexOf(at); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, n); }
  remove() {}
  get firstChild() { return this.childNodes[0] ?? null; } get lastChild() { return this.childNodes[this.childNodes.length - 1] ?? null; }
  contains() { return false; } focus() { document.activeElement = this; } scrollIntoView() {}
  all() { return [this, ...this.childNodes.flatMap((n) => (n.all ? n.all() : [n]))]; }
  querySelectorAll(sel) { const m = /^\[data-focus\]$/.test(sel) ? (n) => n.attrs && 'data-focus' in n.attrs : sel.startsWith('#') ? (n) => n.attrs?.id === sel.slice(1) : (n) => n.tag === sel; return this.all().filter((n) => n.tag && n !== this && m(n)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
  set textContent(v) { this.childNodes = v === '' ? [] : [{ textContent: String(v) }]; }
  getContext() { return { fillRect() {} }; } pause() {} load() {}
}
export function installDom() {
  globalThis.requestAnimationFrame ||= () => 0; globalThis.cancelAnimationFrame ||= () => {};
  globalThis.getComputedStyle ||= () => ({ getPropertyValue: () => "" });
  globalThis.document = { createElement: (t) => new Node(t), createElementNS: (_, t) => new Node(t), createTextNode: (t) => ({ textContent: t }), getElementById: () => null, activeElement: null, body: new Node('body'), addEventListener() {} };
  return new Node('div');
}
