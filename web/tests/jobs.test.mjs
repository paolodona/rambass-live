import { test } from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';

installDom();
const { sentence, patience, jobWidget, isOpen } = await import('../lib/jobs.js');
const { fitView, zoomView, xOf, timeOf, dragged, columns, sayTime } = await import('../lib/waveform.js');
const { verdict, lasts, weighs } = await import('../screens/show.js');

const tick = () => new Promise((r) => { setTimeout(r, 0); });
const NOW = Date.parse('2026-01-02T12:00:00Z');
const server = { id: '1', kind: 'count_in', where: 'server', state: 'running', message: 'Making it now.', progress: 0.5 };
const pc = { ...server, kind: 'stems', where: 'worker', state: 'waiting' };

test('what a waiting job says depends on whether the PC is there', () => {
  assert.match(sentence(pc, { online: false, last_seen: '2026-01-02T09:00:00Z' }, NOW), /is off.*starts by itself.*3 hours ago/);
  assert.match(sentence(pc, { online: false, last_seen: null }, NOW), /is off[^]*on\.$/);
  assert.match(sentence(pc, { online: true, last_seen: null }, NOW), /one thing at a time/);
  assert.equal(sentence({ ...server, state: 'cancelled' }), 'Stopped. Nothing was changed.');
});

test('it looks often at what the site makes, seldom at the PC, never at what is over', () => {
  assert.equal(patience({ jobs: [pc, server] }), 1500);
  assert.equal(patience({ jobs: [pc] }), 5000);
  assert.equal(patience({ jobs: [{ ...pc, state: 'done' }] }), 0);
  assert.equal(isOpen(null), false);
});

function site(answers) {
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push([init.method || 'GET', url.replace('/api/v1', '')]);
    const [status, body] = answers(calls.at(-1), init);
    return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
  };
  return calls;
}
const list = (jobs, more = {}) => ({ jobs, worker: { online: false, last_seen: null },
  kinds: { count_in: { title: 'Make the count-in', where: 'server', can: true, why: '' }, ...more } });
const buttons = (el) => el.querySelectorAll('button').map((b) => b.textContent);
const press = (el, name) => el.querySelectorAll('button').find((b) => b.textContent === name).listeners.click[0]({});

test('start, done, and the page is told exactly once', async () => {
  let jobs = [];
  const calls = site(([method]) => (method === 'POST' ? (jobs = [{ ...server, state: 'waiting' }], [201, jobs[0]]) : [200, list(jobs)]));
  const told = [];
  const job = jobWidget({ ref: 'a/01-b', kind: 'count_in', label: 'Make it', params: () => ({ n: 1 }), onDone: (j) => told.push(j.id) });
  await tick(); await tick();
  assert.deepEqual(buttons(job.el), ['Make it']);
  await press(job.el, 'Make it');
  await tick(); await tick();
  assert.deepEqual(calls[1], ['POST', '/songs/a/01-b/jobs']);
  assert.deepEqual(buttons(job.el), ['Stop']);
  jobs = [{ ...server, state: 'done', message: 'Ready.' }];
  await new Promise((r) => { setTimeout(r, 1700); });
  assert.deepEqual(told, ['1']);
  assert.match(job.el.textContent, /Ready\./);
  assert.deepEqual(buttons(job.el), ['Make it again']);
  const before = calls.length;
  await new Promise((r) => { setTimeout(r, 1700); });
  assert.equal(calls.length, before, 'nothing to wait for, nothing asked');
  job.destroy();
});

test('one that cannot be started says why and offers no button', async () => {
  site(() => [200, list([], { stems: { title: 'x', where: 'worker', can: false, why: 'Upload a recording of the song first.' } })]);
  const job = jobWidget({ ref: 'a/02-b', kind: 'stems', label: 'Split' });
  await tick(); await tick();
  assert.deepEqual(buttons(job.el), []);
  assert.match(job.el.textContent, /Upload a recording/);
  job.destroy();
});

test('a failure keeps its sentence and can be tried again; a no before the start asks nothing', async () => {
  const calls = site(() => [200, list([{ ...server, state: 'failed', message: 'Bar 3 is missing.' }])]);
  const job = jobWidget({ ref: 'a/03-b', kind: 'count_in', label: 'Make it', params: () => null });
  await tick(); await tick();
  assert.match(job.el.textContent, /Bar 3 is missing/);
  await press(job.el, 'Try again');
  assert.equal(calls.filter(([m]) => m === 'POST').length, 0);
  job.destroy();
});

test('two buttons of one song share one question', async () => {
  const calls = site(() => [200, list([])]);
  const both = ['count_in', 'count_in'].map((kind) => jobWidget({ ref: 'a/04-b', kind, label: 'x' }));
  await tick(); await tick(); await tick();
  assert.equal(calls.length, 1);
  assert.deepEqual(both.map((j) => buttons(j.el)), [['x'], ['x']]);
  both.forEach((j) => j.destroy());
});

// ── the picture of a recording ───────────────────────────────────────────
test('zooming keeps the moment under the pointer where it is', () => {
  const view = { start: 10, end: 30 };
  const closer = zoomView(view, 100, 15, 2);
  assert.deepEqual(closer, { start: 12.5, end: 22.5 });
  assert.equal(xOf(closer, 400, 15), xOf(view, 400, 15));
  assert.equal(timeOf(closer, 400, xOf(closer, 400, 17.25)), 17.25);
  assert.deepEqual(zoomView(view, 100, 15, 0.01), { start: 0, end: 100 });
  assert.deepEqual(fitView(95, 115, 100), { start: 80, end: 100 });
  assert.equal(zoomView(view, 100, 15, 1e6).end - zoomView(view, 100, 15, 1e6).start, 0.5);
});

test('a block keeps its length when moved and never turns inside out', () => {
  const item = { start: 10, end: 12, min: 8, max: 20 };
  assert.deepEqual(dragged(item, 'body', 30), { start: 18, end: 20 });
  assert.deepEqual(dragged(item, 'body', 3), { start: 8, end: 10 });
  assert.deepEqual(dragged(item, 'start', 50), { start: 11.9, end: 12 });
  assert.deepEqual(dragged(item, 'end', 1), { start: 10, end: 10.1 });
  assert.deepEqual(dragged({ start: 4 }, 'body', 5.4, { snap: Math.round }), { start: 5, end: undefined });
});

test('columns: the file starts where the offset says, and silence outside it', () => {
  // Two seconds of four pairs a second: quiet, then loud.
  const values = Int8Array.from([0, 0, 0, 0, 0, 0, 0, 0, -9, 9, -9, 9, -9, 9, -9, 9]);
  const drawn = columns({ rate: 4, values }, 1, { start: 0, end: 4 }, 4);
  assert.deepEqual(drawn, [null, [0, 0], [-9, 9], null]);
  assert.equal(columns({ rate: 4, values }, 0, { start: 1.9, end: 2 }, 3).filter(Boolean).length, 3, 'closer than the data still draws');
  assert.equal(sayTime(59.999), '1:00.00');
});

// ── the show ─────────────────────────────────────────────────────────────
test('the verdict on the show', () => {
  const song = { stops: [], waits: [], problem: null, measured: true };
  const show = { songs: [song, { ...song, stops: [{}], measured: false, seconds: null }], seconds: 610, unknown: [] };
  assert.deepEqual([verdict(show).all, verdict(show).line], [false, '1 of 2 songs can be played.']);
  assert.match(verdict(show).length, /At least 10 minutes of music, with 1 song not measured yet/);
  assert.equal(verdict({ ...show, songs: [song] }).all, true);
  assert.equal(verdict({ ...show, songs: [song], unknown: ['x'] }).all, false);
  assert.deepEqual([lasts(59.6), lasts(245.2), weighs(2.4e9), weighs(10)], ['1:00', '4:05', '2.4 GB', '1 MB']);
});
