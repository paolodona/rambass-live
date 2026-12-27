import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { createState } from './dev-fixtures.mjs';
import { songScreen } from '../screens/song.js';

const page = createState().page('tutti-in-fila/09-manlio');
// Only the song itself is served; what a card asks for besides is not there.
globalThis.fetch = async (url) => (String(url).endsWith('/songs/tutti-in-fila/09-manlio')
  ? new Response(JSON.stringify(page), { headers: { 'content-type': 'application/json' } })
  : new Response('', { status: 404 }));

async function open(piece = '') {
  const root = installDom();
  const view = await songScreen(root, { ref: page.ref, piece }, { me: { name: 'Anna', email: 'a@example.com' }, current: () => true });
  const cards = () => root.querySelectorAll('section');
  const showing = () => cards().filter((c) => !c.hidden).map((c) => c.attrs.id);
  const rail = () => root.querySelectorAll('a').filter((a) => String(a.attrs['data-focus']).startsWith('rail-'));
  const current = () => rail().filter((a) => a.attrs['aria-current']).map((a) => a.attrs['data-focus']);
  return { root, view, cards, showing, rail, current };
}

test('one piece shows at a time, the first one to begin with', async () => {
  const s = await open();
  const first = page.pieces[0].key;
  assert.equal(s.cards().length, page.pieces.length + 1);
  assert.deepEqual(s.showing(), [`piece-${first}`]);
  assert.deepEqual(s.current(), [`rail-${first}`]);
});

test('a click in the rail swaps the piece, and a link to a piece opens on it', async () => {
  const s = await open();
  s.rail()[2].listeners.click[0]({ preventDefault() {} });
  assert.deepEqual(s.showing(), [`piece-${page.pieces[1].key}`]);
  assert.deepEqual(s.current(), [`rail-${page.pieces[1].key}`]);
  const linked = await open(page.pieces[2].key);
  assert.deepEqual(linked.showing(), [`piece-${page.pieces[2].key}`]);
  assert.equal(linked.view.jump('no-such-piece'), false);
});

test('a piece is only built once somebody looks at it', async () => {
  const s = await open();
  const body = (key) => s.cards().find((c) => c.attrs.id === `piece-${key}`).childNodes[1];
  assert.equal(body(page.pieces[1].key).childNodes.length, 0);
  s.view.jump(page.pieces[1].key);
  assert.ok(body(page.pieces[1].key).childNodes.length > 0);
});

test('Sections has its own place in the rail, after Facts, and is not one more piece to approve', async () => {
  const s = await open();
  assert.deepEqual(s.rail().slice(0, 3).map((a) => a.attrs['data-focus']), ['rail-facts', 'rail-sections', 'rail-drums']);
  s.view.jump('sections');
  assert.deepEqual(s.showing(), ['piece-sections']);
  assert.equal(s.cards().length, page.pieces.length + 1);
});

test('a card ends with links to what it puts in Google Drive, and only to Google Drive', async () => {
  page.pieces[0].drive_links = [
    { kind: 'file', name: 'lyrics.srt', url: 'https://drive.google.com/file/d/abc/view' },
    { kind: 'folder', name: 'Lyrics', url: 'https://drive.google.com/drive/folders/def' },
    { kind: 'file', name: 'odd', url: 'https://example.com/x' },
  ];
  const s = await open();
  const card = s.cards()[0];
  const foot = card.childNodes.at(-1);
  assert.deepEqual(foot.querySelectorAll('a').map((a) => a.attrs.href),
    ['https://drive.google.com/file/d/abc/view', 'https://drive.google.com/drive/folders/def']);
  assert.equal(s.cards()[2].childNodes.at(-1).querySelectorAll('a').length, 0);
});

test('the rail comes before the player, right on the page: on a phone it is the strip that stays at the top', async () => {
  const s = await open();
  assert.deepEqual(s.root.childNodes.map((n) => n.className || n.attrs.class), ['song-head', 'rail', 'now', 'song-main']);
});

test('earlier versions are one closed line on Facts, and no piece asks for comments', async () => {
  const s = await open();
  const folds = s.root.querySelectorAll('details').filter((d) => /Earlier versions/.test(d.textContent));
  assert.equal(folds.length, 1);
  assert.ok(s.root.querySelector('#piece-facts').querySelectorAll('details').includes(folds[0]));
  assert.doesNotMatch(s.root.textContent, /omment|What changed in this song/);
});
