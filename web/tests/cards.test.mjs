import test from 'node:test';
import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import { installDom } from './dom-stub.mjs';
import { createState, P, TITLE } from './dev-fixtures.mjs';
import { h } from '../lib/dom.js';
import { cardFor } from '../cards/index.js';
import { primaryAction, cardSignature } from '../screens/song.js';
import { comments } from '../lib/comments.js';
import { problem } from '../lib/ui.js';
import { drafts } from '../lib/drafts.js';

const HOSTILE = '<img src=x onerror=alert(1)>';
const song = () => createState().page('tutti-in-fila/09-manlio');
const ctx = () => ({ api: async () => ({}), me: { name: 'Anna', email: 'a@example.com' }, refresh: async () => {}, approve() {}, claim() {}, drafts });
globalThis.fetch = async () => new Response('', { status: 404 });

async function sources() {
  const root = new URL('../', import.meta.url);
  const out = [];
  for (const dir of ['', 'lib/', 'cards/', 'screens/']) {
    for (const f of await readdir(new URL(dir || '.', root))) if (/\.(js|html|css)$/.test(f)) out.push([dir + f, await readFile(new URL(dir + f, root), 'utf8')]);
  }
  return out;
}

test('data becomes text, never markup', () => {
  installDom();
  const el = h('p', {}, HOSTILE);
  assert.equal(el.childNodes[0].tag, undefined);
  assert.equal(el.textContent, HOSTILE);
  assert.throws(() => h('p', { innerHTML: HOSTILE }));
});

test('no page writes markup from strings, and nothing is fetched from elsewhere', async () => {
  for (const [name, text] of await sources()) {
    if (name !== 'lib/dom.js') assert.doesNotMatch(text, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(/, name);
    assert.doesNotMatch(text, /(src|href)="https?:|url\(['"]?https?:|@import|from 'https?:/, name);
    if (name.endsWith('.html')) assert.doesNotMatch(text, /<script(?![^>]*src=)|<style| style=| on\w+=/, `${name}: needs to work under a strict content policy`);
  }
});

test('nobody is shown a command', async () => {
  for (const [name, text] of await sources()) assert.doesNotMatch(text, /['"`>]\s*(rambass|pip|uv|npm|git) \w+/, name);
});

test('there is a card for every piece and each renders with and without outputs', () => {
  const el = installDom();
  const page = song();
  for (const key of P) {
    const piece = page.pieces.find((p) => p.key === key);
    cardFor(key).render(el, piece, page, ctx());
    cardFor(key).render(el, { ...piece, outputs: [] }, page, ctx());
  }
  cardFor('something_new').render(el, { key: 'something_new', outputs: [] }, page, ctx());
  cardFor('constructor').render(el, { key: 'constructor', outputs: [] }, page, ctx());
});

test('each card leads with one action that fits its state', () => {
  const page = song();
  const label = (key, state, more = {}) => primaryAction({ key, title: TITLE[key], state, ...more }, page, ctx(), cardFor(key))?.label;
  assert.equal(label('drums', 'needs_listen'), 'Approve');
  assert.equal(label('drums', 'approved'), undefined);
  assert.equal(label('facts', 'in_progress'), 'Fill in the facts');
  assert.equal(label('rehearsed', 'missing'), 'We have rehearsed it');
  assert.equal(label('lyrics', 'missing'), "I'm on it");
  assert.equal(label('lyrics', 'missing', { claimed_by: 'Luca' }), undefined);
});

test('a comment or a claim does not redraw a card, a new file does', () => {
  const page = song(); const piece = page.pieces[4];
  const before = cardSignature(piece, page);
  assert.equal(cardSignature({ ...piece, claimed_by: 'x', comments: [1] }, page), before);
  assert.notEqual(cardSignature({ ...piece, fingerprint: 'new' }, page), before);
});

test('comments: hostile text stays text, only mine can be deleted, typing is kept', () => {
  installDom();
  const page = song();
  const piece = { key: 'drums', title: 'Drums', comments: [{ id: 1, text: HOSTILE, author: 'Luca', mine: false }, { id: 2, text: 'ok', author: 'Anna', mine: true }] };
  drafts.set(`${page.ref}.drums.comment`, 'half a sent');
  const el = comments(piece, page, ctx());
  assert.equal(el.querySelectorAll('img').length, 0);
  assert.ok(el.textContent.includes(HOSTILE));
  assert.equal(el.querySelectorAll('button').filter((b) => b.textContent === 'Delete').length, 1);
  assert.equal(el.querySelector('textarea').value, 'half a sent');
  drafts.clear(`${page.ref}.drums.comment`);
});

test('a refused facts save keeps the typed text and says who was first', async () => {
  const el = installDom();
  const page = song();
  const { ApiError } = await import('../api.js');
  const c = { ...ctx(), api: async () => { throw new ApiError(409, { error: 'conflict', author: 'Luca' }); } };
  const piece = page.pieces[0];
  cardFor('facts').render(el, piece, page, c);
  const bpm = el.querySelector('#fact-bpm');
  bpm.value = '116,03'; bpm.listeners.input[0]();
  await el.querySelector('form').listeners.submit[0]({ preventDefault() {} });
  assert.match(el.textContent, /Luca saved a newer version first.*What you typed is still here/);
  cardFor('facts').render(el, piece, { ...page, version: 'v2' }, c);
  assert.equal(el.querySelector('#fact-bpm').value, '116,03');
  assert.match(el.textContent, /Saved now: 60/);
  drafts.clear(`${page.ref}.facts`);
});

test('problems are sentences', () => {
  installDom();
  assert.match(problem({ name: 'ApiError', message: 'Too big.' }).textContent, /Too big/);
  assert.match(problem({ name: 'ApiError', conflict: true, author: '', message: 'This changed while you were listening.' }).textContent, /while you were listening/);
});
