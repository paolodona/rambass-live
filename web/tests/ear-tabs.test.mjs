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
  return { view, labels: () => tabs().map((b) => b.textContent), on: () => tabs().find((b) => b.attrs['aria-selected'] === 'true')?.textContent };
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

test('A bar 1 the site found is used, and can be saved with the song', async () => {
  installDom();
  const asked = [];
  const withSound = createState().page('tutti-in-fila/09-manlio');
  const view = byEar(withSound, { drafts, refresh() {}, api: async (path, more) => {
    asked.push([more?.method || 'GET', path.split('/').at(-1), more?.json]);
    if (more?.method === 'PUT') return { recording: { source: 'x.wav', anchors: [{ bar: 1, beat: 1, at: more.json.at }] }, tempo_changes: [] };
    return path.endsWith('/bar-one') ? { guess: 1.947 } : { recording: null, tempo_changes: [] };
  } });
  view.mode(['sections', 'bar1']);
  await view.start();
  const press = (key) => view.el.querySelectorAll('button').find((b) => b.attrs['data-focus'] === key);
  press('tab-bar1').listeners.click[0]({});
  assert.match(view.el.textContent, /Now at 1\.95 seconds/);
  press('one-save').listeners.click[0]({ currentTarget: press('one-save') });
  await new Promise((done) => setTimeout(done, 0));
  assert.deepEqual(asked.at(-1), ['PUT', 'bar-one', { at: 1.947 }]);
  assert.equal(press('one-save'), undefined);
});

test('A bar 1 marked by ear can be saved over measured beats', async () => {
  installDom();
  const song = createState().page('tutti-in-fila/09-manlio');
  const path = 'source/song.wav';
  drafts.set(`${song.ref}.byear`, { barOne: { [path]: 0.34 } });
  const measured = { source: 'song.wav', anchors: [{ bar: 1, beat: 1, at: 0.352 }, { bar: 2, beat: 1, at: 2.4 }] };
  const view = byEar(song, { drafts, refresh() {}, api: async () => ({ recording: measured, tempo_changes: [] }) });
  view.mode(['bar1']);
  await view.start();
  assert.ok(view.el.querySelectorAll('button').find((b) => b.attrs['data-focus'] === 'one-save'));
  drafts.clear(`${song.ref}.byear`);
});

