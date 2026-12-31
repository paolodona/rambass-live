import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import { cardFor } from '../cards/index.js';
import { cardSignature, driveLine } from '../screens/song.js';
import { waveBar } from '../editors/drums-grid.js';

const page = createState().page('tutti-in-fila/09-manlio');
const drums = page.pieces.find((p) => p.key === 'drums');
globalThis.fetch = async () => new Response('', { status: 404 });
const ctx = { api: async () => null, drafts: new Map(), refresh() {} };
const card = (studio) => { const el = installDom(); cardFor('drums').render(el, { ...drums, studio, outputs: [] }, page, ctx); return el; };

test('the card says how the studio kit recording stands, with a way to make it where it is needed', () => {
  assert.match(card('old').textContent, /older than the drum part/);
  assert.match(card('none').textContent, /not made yet/);
  assert.match(card('current').textContent, /up to date/);
  assert.equal(card('current').querySelectorAll('div').filter((d) => (d.attrs.class || d.className) === 'making').length, 0);
  assert.equal(card('old').querySelectorAll('div').filter((d) => (d.attrs.class || d.className) === 'making').length, 1);
  assert.doesNotMatch(card('').textContent, /Studio kit recording/);
});

test('an old recording is said plainly: the grid does not need it made again', () => {
  const said = card('old').querySelectorAll('p').find((p) => /older than the drum part/.test(p.textContent));
  assert.equal(said.attrs.class || said.className, 'quiet');
});

test('the card is drawn again when the recording gets old', () => {
  assert.notEqual(cardSignature({ ...drums, studio: 'old' }, page), cardSignature({ ...drums, studio: 'current' }, page));
});

test('the Drive sentence is left out where the links already say it', () => {
  installDom();
  assert.equal(driveLine({ state: 'synced' }, true), null);
  assert.match(driveLine({ state: 'synced' }, false).textContent, /Also in Google Drive/);
  assert.match(driveLine({ state: 'waiting' }, true).textContent, /Waiting/);
});

test('the picture of the recording stands on a middle line, above and below', () => {
  const [y, tall] = waveBar(-0.5, 0.5, 0.5, 100);
  assert.ok(y < 5 && Math.abs(y + tall - (100 - y)) < 1e-9, 'a full peak fills both halves evenly');
  const [up, only] = waveBar(0, 0.5, 0.5, 100);
  assert.ok(up < 5 && Math.abs(up + only - 50) < 1e-9);
  assert.equal(waveBar(0, 0, 0.5, 100)[1], 1);
});

test('a card with a drum part offers it with one track for each drum', () => {
  const links = (studio) => card(studio).querySelectorAll('a').map((a) => a.attrs.href);
  assert.deepEqual(links('old'), ['/api/v1/songs/tutti-in-fila/09-manlio/drums/by-drum.mid']);
  assert.deepEqual(links(''), []);
});
