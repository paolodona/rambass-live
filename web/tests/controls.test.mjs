// A control looks like what it does: a tab goes somewhere, a switch stays on or off, a joined
// group is one choice of several, and only what is left, a plain button, does something.
import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import { tabStrip } from '../lib/ui.js';
import { byEar } from '../editors/arrangement.js';
import { pitchSwitch } from '../lib/pitch.js';
import { drafts } from '../lib/drafts.js';
import { h } from '../lib/dom.js';

const ITEMS = [['one', 'One'], ['two', 'Two'], ['three', 'Three']];
const classes = (el) => String(el.attrs.class || '').split(' ');

function strip(current) {
  installDom();
  const list = h('div', { class: 'tabs', role: 'tablist' });
  const picked = [];
  const draw = (at) => tabStrip(list, ITEMS, at, (key) => { picked.push(key); draw(key); }, 'x');
  draw(current);
  const tabs = () => list.querySelectorAll('button');
  const press = (at, key) => { let held = 0; tabs()[at].listeners.keydown[0]({ key, preventDefault() { held += 1; }, stopPropagation() {} }); return held; };
  return { tabs, picked, press };
}

test('A tab is not a button that does something', () => {
  const t = strip('two');
  assert.deepEqual(t.tabs().map((b) => b.attrs.role), ['tab', 'tab', 'tab']);
  assert.deepEqual(t.tabs().map((b) => b.attrs['aria-selected']), ['false', 'true', 'false']);
  for (const b of t.tabs()) {
    assert.ok(classes(b).includes('tab') && !classes(b).includes('btn'));
    assert.equal(b.attrs['aria-pressed'], undefined);
  }
});

test('Tab reaches the strip once, and the arrows move along it', () => {
  const t = strip('one');
  assert.deepEqual(t.tabs().map((b) => b.attrs.tabindex), ['0', '-1', '-1']);
  t.press(0, 'ArrowLeft');
  assert.equal(document.activeElement.textContent, 'Three');
  t.press(2, 'ArrowRight');
  t.press(0, 'End');
  t.press(2, 'Home');
  assert.deepEqual(t.picked, ['three', 'one', 'three', 'one']);
  assert.equal(t.press(0, 'a'), 0, 'every other key is left to the page');
});

async function ear() {
  installDom();
  const s = createState().page('tutti-in-fila/09-manlio');
  const view = byEar({ ...s, pieces: s.pieces.map((p) => ({ ...p, outputs: [] })) }, { drafts, api: async () => ({ recording: null, tempo_changes: [] }), refresh() {} });
  view.mode(['bar1', 'sections']);
  await view.start();
  const button = (key) => view.el.querySelectorAll('button').find((b) => b.attrs['data-focus'] === key);
  return { view, button };
}

test('Under the sound, Click and Repeat are switches and the steps are actions', async () => {
  const { button } = await ear();
  for (const key of ['ear-click', 'ear-repeat']) assert.ok(classes(button(key)).includes('toggle'), key);
  assert.ok(!classes(button('ear-Back one bar')).includes('toggle'));
  assert.ok(classes(button('tab-bar1')).includes('tab'));
});

test('The panel says which tab it belongs to', async () => {
  const { view, button } = await ear();
  const panel = view.el.querySelectorAll('div').find((d) => d.attrs.role === 'tabpanel');
  assert.equal(panel.attrs['aria-labelledby'], button('tab-sections').attrs.id);
  button('tab-bar1').listeners.click[0]({});
  assert.equal(panel.attrs['aria-labelledby'], button('tab-bar1').attrs.id);
});

test('The two pitches are one choice, joined', () => {
  installDom();
  const el = pitchSwitch({ ref: 'p/seg', pitch: { shift: -1 } });
  const group = el.querySelectorAll('div').find((d) => classes(d).includes('seg'));
  assert.equal(group.querySelectorAll('button').length, 2);
});
