import test from 'node:test';
import assert from 'node:assert/strict';
import * as m from '../editors/lyrics-model.js';

const texts = (cues) => cues.map((c) => c.text);
const times = (cues) => cues.map((c) => [c.start, c.end]);
const at = (...spans) => spans.map(([s, e, text = 'due parole']) => m.line(text, s, e));

test('pasted words become short phrases in the house style', () => {
  const { cues, left } = m.fromWords('[Strofa 1]\nMi-  La-  Si7\nSe io fossi Superman, farei benzina, gli aeroplani agli incroci sposterei,\n\nRitornello:\nCHE PALLE! Ad ogni donna che vedo\r\n(la terza??)\nLa\n');
  assert.deepEqual(texts(cues), ['Se io fossi Superman,', 'farei benzina,', 'gli aeroplani agli incroci sposterei,',
    'CHE PALLE!', 'Ad ogni donna che vedo', '(la terza??)', 'La']);
  assert.deepEqual(left, ['[Strofa 1]', 'Mi-  La-  Si7', 'Ritornello:']);
  assert.equal(cues[3].para, true);
  assert.ok(cues.every((c) => c.start === null));
});

test('no phrase is long, none ends on an article, and no word is lost', () => {
  const text = 'io quando sono arrivato non mi sono presentato perché già sapevano io chi ero e allora andiamo nella casa della nonna di Paolo';
  const parts = m.phrases(text);
  assert.equal(parts.join(' '), text);
  for (const p of parts) {
    assert.ok(p.split(' ').length <= 5 && p.split(' ').length > 1, p);
    assert.doesNotMatch(p, / (il|la|di|e|non|della)$/);
  }
  assert.deepEqual(m.phrases('Sì, certo'), ['Sì, certo']);
  assert.deepEqual(m.phrases('E non ti ASS...'), ['E non ti ASS...']);
  assert.deepEqual(m.phrases('Supercalifragilistichespiralidoso'), ['Supercalifragilistichespiralidoso']);
});

test('words survive the round trip through the plain file', () => {
  const text = 'uno due\ntre\n\nquattro';
  assert.equal(m.toWords(m.fromWords(text).cues), text);
  assert.deepEqual(texts(m.fromWords('Intro\nuna riga lunga con sei parole', { split: false }).cues), ['Intro', 'una riga lunga con sei parole']);
});

test('splitting shares the time by words, joining gives it back', () => {
  const cues = at([1000, 5000, 'uno due tre quattro']);
  const two = m.splitAt(cues, 0, 3);
  assert.deepEqual(texts(two), ['uno', 'due tre quattro']);
  assert.deepEqual(times(two), [[1000, 1999], [2000, 5000]]);
  assert.deepEqual(times(m.joinNext(two, 0)), [[1000, 5000]]);
  assert.equal(m.joinNext(two, 0)[0].text, 'uno due tre quattro');
  assert.equal(m.splitAt(cues, 0, 0), cues);
  assert.equal(m.joinNext(cues, 0), cues);
  assert.equal(m.middle('Ad ogni donna'), 7);
});

test('a draft of whole sentences is cut into phrases inside its own time', () => {
  const out = m.shorten(at([0, 9000, 'corriere con le mani, le vecchiette aiuterei ad attraversar la strada']));
  assert.ok(out.length >= 3);
  assert.equal(out[0].start, 0); assert.equal(out.at(-1).end, 9000);
  for (let i = 1; i < out.length; i += 1) assert.equal(out[i].start, out[i - 1].end + 1);
});

test('tapping: each line ends where the next begins', () => {
  let c = m.fromWords('uno\ndue\ntre').cues;
  c = m.tap(c, 0, 1000); c = m.tap(c, 1, 2500.4);
  assert.deepEqual(times(c), [[1000, 2499], [2500, null], [null, null]]);
  c = m.release(c, 1, 3000); c = m.tap(c, 2, 9000);
  assert.deepEqual(times(m.closed(c)), [[1000, 2499], [2500, 3000], [9000, 10000]]);
});

test('a forgotten line does not stay up through the solo', () => {
  let c = m.fromWords('uno\ndue').cues;
  c = m.tap(m.tap(c, 0, 1000), 1, 60000);
  assert.deepEqual(times(c)[0], [1000, 5000]);
});

test('tapping again moves the join and hands back what it overtakes', () => {
  const c = at([1000, 1999], [2000, 2999], [3000, 4000], [9000, 9500]);
  assert.deepEqual(times(m.closed(m.tap(c, 1, 2300))), [[1000, 2299], [2300, 2999], [3000, 4000], [9000, 9500]]);
  assert.deepEqual(times(m.tap(c, 1, 3500)), [[1000, 3499], [3500, null], [null, null], [9000, 9500]]);
  assert.equal(m.tap(c, 1, 500)[1].start, 1100);      // never before the line in front of it
  assert.equal(m.dueAt(c, 2500), 2);
  assert.equal(m.dueAt(c, 99999), 4);
});

test('dragging: touching edges move together, others stop at their neighbour', () => {
  const c = at([1000, 1999], [2000, 3000], [4000, 5000]);
  assert.deepEqual(times(m.setEdge(c, 1, 'start', 1500)), [[1000, 1499], [1500, 3000], [4000, 5000]]);
  assert.deepEqual(times(m.setEdge(c, 1, 'start', 0))[0], [1000, 1100]);
  assert.deepEqual(times(m.setEdge(c, 1, 'end', 4500))[1], [2000, 3999]);
  assert.deepEqual(times(m.setEdge(c, 2, 'end', 100))[2], [4000, 4100]);
  assert.deepEqual(times(m.moveLine(c, 1, 2200)), [[1000, 2199], [2200, 3200], [4000, 5000]]);
  assert.deepEqual(times(m.moveLine(c, 1, 9000))[1], [2999, 3999]);
  assert.deepEqual(times(m.moveLine(c, 0, -50))[0], [0, 999]);
});

test('moving many lines stops at zero and at the line before', () => {
  const c = at([1000, 1999], [2000, 3000], [4000, 5000]);
  assert.deepEqual(times(m.shiftFrom(c, 0, 250)), [[1250, 2249], [2250, 3250], [4250, 5250]]);
  assert.deepEqual(times(m.shiftFrom(c, 0, -5000)), [[0, 999], [1000, 2000], [3000, 4000]]);
  assert.deepEqual(times(m.shiftFrom(c, 1, -5000)), [[1000, 1100], [1101, 2101], [3101, 4101]]);
  assert.deepEqual(times(m.shiftFrom(c, 2, -5000))[2], [3001, 4001]);
});

test('no change ever makes lines cross', () => {
  let seed = 7; const rnd = (n) => { seed = (seed * 16807) % 2147483647; return seed % n; };
  let c = at(...Array.from({ length: 12 }, (_, i) => [i * 1000, i * 1000 + (i % 3 ? 999 : 600)]));
  for (let step = 0; step < 3000; step += 1) {
    const i = rnd(c.length); const t = rnd(14000);
    c = [() => m.setEdge(c, i, 'start', t), () => m.setEdge(c, i, 'end', t), () => m.moveLine(c, i, t), () => m.shiftFrom(c, i, t - 7000), () => m.moveTo(c, i, t), () => m.slide(c, i, (t % 401) - 200),
      () => m.closed(m.tap(c, i, t)), () => m.fillHoles(c)][rnd(8)]();
    const timed = m.closed(c).filter((x) => x.start !== null);
    timed.forEach((x, k) => {
      assert.ok(Number.isInteger(x.start) && x.start >= 0 && x.end > x.start, `step ${step}: ${JSON.stringify(times(timed))}`);
      if (k) assert.ok(x.start > timed[k - 1].end, `step ${step}: ${JSON.stringify(times(timed))}`);
    });
  }
});

test('lines without a time between timed ones are found and spaced out', () => {
  const c = [m.line('uno', 1000, 1900), m.line('due'), m.line('tre'), m.line('quattro', 5000, 6000), m.line('cinque')];
  assert.deepEqual(m.holes(c), [1, 2]);
  const full = m.fillHoles(c);
  assert.deepEqual(m.holes(full), []);
  assert.ok(full[1].start > 1900 && full[2].end < 5000);
  assert.equal(m.waiting(full), 1);
});

test('what goes to the server is in seconds and only what has a time and words', () => {
  const c = [m.line('uno', 1000, null), m.line('  ', 2500, 2600), m.line('due')];
  assert.deepEqual(m.toServer(c), [{ start: 1, end: 2, text: 'uno' }]);
  assert.deepEqual(times(m.fromServer([{ start: 8, end: 9.479, text: 'x' }])), [[8000, 9479]]);
});

test('the clocks: a shift, a map measured bar by bar, and back again', () => {
  const base = m.clockMap([[0, 8]]);
  assert.equal(base.toShow(1), 9); assert.equal(base.toMedia(9), 1);
  const rec = m.clockMap([[0.7, 8], [41.7, 48], [80, 88]]);
  assert.equal(rec.toShow(0.7), 8); assert.equal(rec.toShow(41.7), 48);
  for (const t of [-3, 0, 5, 41.7, 60, 200]) assert.ok(Math.abs(rec.toMedia(rec.toShow(t)) - t) < 1e-9);
});

test('times are written and read the same way', () => {
  assert.equal(m.stamp(62350), '1:02.35'); assert.equal(m.stamp(59999, 3), '0:59.999'); assert.equal(m.stamp(59999), '1:00.00');
  assert.equal(m.readStamp('1:02.35'), 62350); assert.equal(m.readStamp('62,3'), 62300); assert.equal(m.readStamp('7'), 7000);
  for (const bad of ['', 'x', '1:75', '-3']) assert.equal(m.readStamp(bad), null);
});

test('long lines break as in the video', () => {
  const size = (s) => s.length;
  assert.deepEqual(m.wrap('uno due tre quattro cinque', size, 20), ['uno due tre', 'quattro cinque']);
  assert.deepEqual(m.wrap('corto\nsotto', size, 20), ['corto', 'sotto']);
  assert.deepEqual(m.wrap('parolalunghissimasenzaspazi', size, 5), ['parolalunghissimasenzaspazi']);
});

test('undo takes a whole drag back, not each pixel of it', () => {
  const u = m.undoable([1]);
  u.set([2], 'drag'); u.set([3], 'drag'); u.settle(); u.set([4], 'drag');
  assert.ok(u.undo()); assert.deepEqual(u.now, [3]);
  assert.ok(u.undo()); assert.deepEqual(u.now, [1]);
  assert.equal(u.undo(), false);
  assert.ok(u.redo()); assert.deepEqual(u.now, [3]);
  u.set([9]); assert.equal(u.canRedo, false);
});

const heard = (...rows) => rows.map(([text, start, end]) => ({ text, start, end }));
const HELD = heard(['Io', 1000, 1300], ['ho', 1300, 1500], ['lavorato', 1500, 4200], ['a', 6000, 6100], ['Roma', 6100, 7000]);

test('a split starts the second half when its first word is sung, not by the length of the text', () => {
  const whole = [m.line('Io ho lavorato a Roma', 1000, 7000)];
  const got = m.splitAt(whole, 0, 'Io ho lavorato'.length, HELD);
  assert.deepEqual(got.map((c) => [c.text, c.start, c.end]), [['Io ho lavorato', 1000, 5999], ['a Roma', 6000, 7000]]);
  // Without what was heard it is a guess by the number of words, as before.
  assert.equal(m.splitAt(whole, 0, 'Io ho lavorato'.length)[1].start, 4600);
});

test('a corrected word keeps the time of the one it replaced, capitals and accents do not matter', () => {
  const c = m.line('IO HO LAVORÀTO a Rimini', 1000, 7000);
  assert.equal(m.sungAt(c, 3, HELD), 6000);
  assert.equal(m.sungAt(c, 4, HELD), 6100);
  assert.equal(m.sungAt(m.line('Io ho faticato a Roma', 1000, 7000), 2, HELD), 1500);
});

test('in a refrain the word of this line counts, not the same word of the line before', () => {
  const io = heard(...Array.from({ length: 8 }, (_, i) => ['io', 1000 + i * 500, 1400 + i * 500]));
  assert.equal(m.sungAt(m.line('io io io io', 3000, 4900), 2, io), 4000);
});

test('a word nobody heard is not given a time outside its line', () => {
  assert.equal(m.sungAt(m.line('Tutto diverso qui', 20000, 22000), 1, HELD), null);
  assert.equal(m.sungAt(m.line('Io ho', null, null), 1, HELD), null);
  const long = m.shorten([m.line('Io ho lavorato. A Roma!', 1000, 7000)], HELD);
  assert.deepEqual(long.map((c) => c.start), [1000, 6000]);
});

// Tutti In Fila, 1:00.38: "later" moved only the start, until the line was up for 100 ms.
const squashed = () => at([58978, 60376, 'Tutti dritti!'], [60377, 60477, 'Tutti in fila!!!'], [87192, 88218, 'ti regalo']);

test('moving a line later takes all of it, and gives a squeezed one its time back', () => {
  const c = m.slide(squashed(), 1, 100);
  assert.deepEqual(times(c), [[58978, 60476], [60477, 61527], [87192, 88218]]);
  assert.deepEqual(times(m.slide(c, 1, 100))[1], [60577, 61627]);
});

test('a line goes far into empty space, and the one before does not stay up with it', () => {
  const c = m.moveTo(squashed(), 1, 75000);
  assert.deepEqual(times(c), [[58978, 60376], [75000, 76050], [87192, 88218]]);
  assert.deepEqual(times(m.moveTo(squashed(), 1, 99000))[1], [86141, 87191]); // up to the next one
});

test('a line that touches gives way while it can still be read, and no further', () => {
  const room = at([1000, 2000], [2001, 5000]);
  assert.deepEqual(times(m.slide(room, 0, 100)), [[1100, 2100], [2101, 5000]]);
  const tight = at([1000, 2000], [2001, 2601], [9000, 9500]);
  assert.equal(m.slide(tight, 0, 100), tight);
  assert.deepEqual(times(m.slide(tight, 1, -100)), [[1000, 1900], [1901, 2501], [9000, 9500]]);
});

test('a start put past the end of its line takes the line there', () => {
  assert.deepEqual(times(m.setStart(squashed(), 1, 70000))[1], [70000, 71050]);
  assert.deepEqual(times(m.setStart(at([1000, 3000]), 0, 1500)), [[1500, 3000]]);
});

test('the empty stretches are known, so they can be shown', () => {
  assert.equal(m.silenceAfter(squashed(), 1), 26715);
  assert.equal(m.silenceAfter(squashed(), 0), 0);   // a breath is not a stretch
  assert.equal(m.silenceAfter(squashed(), 2), 0);
});
