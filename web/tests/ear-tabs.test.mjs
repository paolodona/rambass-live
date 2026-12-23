import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import { byEar } from '../editors/arrangement.js';
import { drafts } from '../lib/drafts.js';

// No recording, so nothing has to be fetched or decoded.
const song = () => { const s = createState().page('tutti-in-fila/09-manlio'); return { ...s, pieces: s.pieces.map((p) => ({ ...p, outputs: [] })) }; };

async function tabsFor(names) {
  installDom();
  const view = byEar(song(), { drafts, api: async () => ({ recording: null, tempo_changes: [] }), refresh() {} });
  view.mode(names);
  await view.start();
  const tabs = () => view.el.querySelectorAll('button').filter((b) => String(b.attrs['data-focus']).startsWith('tab-'));
  return { view, labels: () => tabs().map((b) => b.textContent), on: () => tabs().find((b) => b.attrs['aria-pressed'] === 'true')?.textContent };
}

test('Sections opens on the sections, with Bar 1 at hand', async () => {
  const t = await tabsFor(['sections', 'bar1']);
  assert.deepEqual(t.labels(), ['Bar 1', 'Sections']);
  assert.equal(t.on(), 'Sections');
});

test('Song facts offers tempo, bar 1 and the last bar, and switching moves the tools over', async () => {
  const t = await tabsFor(['tempo', 'bar1', 'last']);
  assert.deepEqual(t.labels(), ['Tempo', 'Bar 1', 'Last bar']);
  t.view.mode(['sections', 'bar1']);
  assert.equal(t.on(), 'Sections');
});
