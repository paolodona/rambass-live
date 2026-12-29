import test from 'node:test';
import assert from 'node:assert/strict';
import * as R from '../editors/arrangement-rules.js';

const facts = { bpm: 120, time_signature: '4/4', count_in_bars: 2, bars: 40 };
const near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) <= by, `${a} is not within ${by} of ${b}`);

// A person tapping: about 20 ms of scatter, the same every run.
function taps(bpm, n, scatter = 0.02) {
  let seed = 7;
  const noise = () => { seed = (seed * 16807) % 2147483647; return (seed / 2147483647 - 0.5) * 2 * scatter * 1.7; };
  return Array.from({ length: n }, (_, i) => 3 + (i * 60) / bpm + noise());
}

test('a steady grid goes both ways and starts at bar 1', () => {
  const g = R.makeGrid({ bpm: 120, num: 4, den: 4, barOne: 0.7 });
  near(g.timeAt(0), 0.7); near(g.timeAt(4), 2.7); near(g.beatAt(2.7), 4);
  const eighths = R.makeGrid({ bpm: 100, num: 6, den: 8 });
  near(eighths.timeAt(6), 1.8);
});

test('measured beats bend the grid and carry on at both ends', () => {
  const g = R.makeGrid({ bpm: 60, num: 4, den: 4, anchors: [{ bar: 1, beat: 1, at: 0.7 }, { bar: 2, beat: 1, at: 4.8 }, { bar: 3, beat: 1, at: 8.7 }] });
  assert.equal(g.steady, false);
  near(g.timeAt(2), 2.75); near(g.timeAt(4), 4.8); near(g.beatAt(4.8), 4); near(g.beatAt(6.75), 6);
  near(g.timeAt(-4), -3.4); near(g.timeAt(12), 12.6); near(g.beatAt(12.6), 12); near(g.beatAt(-3.4), -4);
});

test('positions are musical inside and Reaper bars in words', () => {
  assert.deepEqual(R.toBar(78, 4), { bar: 20, beat: 3 });
  assert.deepEqual(R.toBar(-1, 4), { bar: 0, beat: 4 });
  assert.deepEqual(R.toBar(7.9999999, 4), { bar: 3, beat: 1 });
  assert.equal(R.toBeats({ bar: 20, beat: 3 }, 4), 78);
  assert.equal(R.sayPosition({ bar: 20, beat: 3 }, facts), 'bar 22 beat 3');
  assert.equal(R.sayPosition({ bar: 1, beat: 1 }, facts), 'bar 3');
});

test('what sounds while something repeats', () => {
  assert.deepEqual(R.heard(5, null, 1, 2), [{ after: 1, from: 6, to: 7 }]);
  const parts = R.heard(9, { from: 8, to: 10 }, 0, 4);
  assert.deepEqual(parts.map((p) => [p.after, Math.round(p.from * 1e6) / 1e6, Math.round(p.to * 1e6) / 1e6]), [[0, 9, 10], [1, 8, 10], [3, 8, 9]]);
  assert.equal(R.heard(11, { from: 8, to: 10 }, 0, 4).length, 1);
});

test('tapping finds the tempo and says how sure it is', () => {
  assert.equal(R.tapTempo(taps(116, 7)), null);
  const short = R.tapTempo(taps(116.03, 12)); const long = R.tapTempo(taps(116.03, 96));
  near(long.bpm, 116.03, long.plusMinus); near(long.bpm, 116.03, 0.15);
  assert.ok(long.plusMinus < short.plusMinus / 4, 'more taps, less doubt');
  assert.ok(long.spreadMs > 5 && long.spreadMs < 35);
});

test('missed beats, a slip of the finger and a false start do not move it', () => {
  const clean = taps(100, 64, 0.012);
  const messy = clean.filter((_, i) => i !== 10 && i !== 11 && i !== 40);
  messy.splice(20, 0, (messy[19] + messy[20]) / 2);
  messy.unshift(messy[0] - 0.25);
  const t = R.tapTempo(messy);
  near(t.bpm, 100, 0.15);
  assert.equal(t.dropped, 2);
});

test('a tap can be more or less than a quarter note', () => {
  assert.equal(R.tapKinds({ num: 12, den: 8 })[0].quarters, 1.5);
  assert.equal(R.tapKinds({ num: 7, den: 8 })[0].quarters, 0.5);
  assert.equal(R.tapKinds({ num: 4, den: 4 })[0].quarters, 1);
  near(R.tapTempo(taps(60, 40), 1.5).bpm, 90, 0.4);
});

test('one beat late in the song settles the tempo, one near the start does not', () => {
  const g = R.makeGrid({ bpm: 117, num: 4, den: 4, barOne: 0.35 });
  const real = R.makeGrid({ bpm: 116.8, num: 4, den: 4, barOne: 0.35 });
  const found = R.tempoFromBeat(g, real.timeAt(200), 117);
  assert.equal(found.beat, 200); near(found.bpm, 116.8, 0.001);
  assert.equal(R.tempoFromBeat(g, real.timeAt(8), 117), null);
});

test('one per cent is seconds over a song', () => {
  near(R.slip(116.03, 116.03 * 1.01, { ...facts, bars: 147 }), 3.01, 0.05);
});

const song = (over = {}) => ({ facts, pieces: [
  { key: 'facts', title: 'Song facts', state: 'approved', outputs: [] },
  { key: 'backing', title: 'Backing track', state: 'approved', outputs: [{}] },
  { key: 'count_in', title: 'Count-in', state: 'missing', outputs: [] },
  { key: 'lyrics', title: 'Lyrics', state: 'needs_listen', outputs: [{}] }], ...over });

test('a change of tempo or count-in says beforehand what it costs', () => {
  const tempo = R.consequences(song(), { bpm: 121 }).join(' ');
  assert.match(tempo, /needs a new mix/); assert.match(tempo, /drift/);
  assert.match(tempo, /checked again: Song facts, Backing track\./);
  assert.doesNotMatch(tempo, /count-in/i);
  const count = R.consequences(song(), { count_in_bars: 1 }).join(' ');
  assert.match(count, /2\.0 seconds too late/); assert.doesNotMatch(count, /new mix/);
  assert.match(R.consequences(song(), { count_in_bars: 3 }).join(' '), /2\.0 seconds too early/);
  assert.deepEqual(R.consequences(song(), { notes: 'x' }), []);
});

test('the drums say beforehand what a new tempo or one section left does to them', () => {
  const drums = { key: 'drums', title: 'Drums', state: 'needs_listen', outputs: [{ path: 'midi/drums-raw.mid' }, { path: 'midi/drums-consolidated.mid' }] };
  const s = song({ pieces: [drums] });
  assert.match(R.consequences(s, { bpm: 121 }).join(' '), /written out from the recording again|have them written out/);
  assert.match(R.consequences(s, { sections: [{}] }).join(' '), /only one section/);
  assert.doesNotMatch(R.consequences(s, { sections: [{}, {}] }).join(' '), /only one section/);
  assert.doesNotMatch(R.consequences(song({ pieces: [{ ...drums, outputs: [{ path: 'midi/drums-restored.mid' }] }] }), { bpm: 121 }).join(' '), /written out/);
});

const saved = [{ name: 'intro', bar: 1, beat: 1 }, { name: 'verse-1', bar: 5, beat: 3 }, { name: 'chorus', bar: 13, beat: 1 }];

test('rows carry where a section was, so what the page does not show moves along', () => {
  const rows = R.toRows(saved);
  assert.equal(R.changedSections(rows, saved), false);
  rows[1].bar = 6; rows[2].gone = true; rows.push(R.newRow('outro', { bar: 30, beat: 1 }));
  assert.equal(R.changedSections(rows, saved), true);
  assert.deepEqual(R.toSend(rows), [{ name: 'intro', bar: 1, beat: 1, was: { bar: 1, beat: 1 } },
    { name: 'verse-1', bar: 6, beat: 3, was: { bar: 5, beat: 3 } }, { name: 'outro', bar: 30, beat: 1, was: null }]);
});

test('somebody else saved first: mine and theirs, both kept', () => {
  const rows = R.toRows(saved);
  rows[1].name = 'verse'; rows.push(R.newRow('outro', { bar: 30, beat: 1 }));
  const theirs = [{ name: 'intro', bar: 1, beat: 1 }, { name: 'verse-1', bar: 6, beat: 1 }, { name: 'break', bar: 20, beat: 1 }];
  const both = R.rebase(saved, rows, theirs);
  assert.deepEqual(R.toSend(both), [
    { name: 'intro', bar: 1, beat: 1, was: { bar: 1, beat: 1 } },
    { name: 'verse', bar: 5, beat: 3, was: { bar: 6, beat: 1 } },   // renamed by me, moved by them
    { name: 'break', bar: 20, beat: 1, was: { bar: 20, beat: 1 } },
    { name: 'outro', bar: 30, beat: 1, was: null }]);
  // Every `was` names a section that is really there, or the server would refuse it.
  for (const r of both) if (r.was) assert.ok(theirs.some((t) => t.bar === r.was.bar && t.beat === r.was.beat));
});

test('a section I deleted stays deleted, one they deleted and I moved comes back as new', () => {
  const rows = R.toRows(saved);
  rows[0].gone = true; rows[2].bar = 14;
  const both = R.rebase(saved, rows, saved.slice(0, 2));
  assert.deepEqual(R.toSend(both).map((r) => [r.name, r.was]), [['verse-1', { bar: 5, beat: 3 }], ['chorus', null]]);
});

test('what cannot be saved is said at the row, in Reaper bars', () => {
  const rows = R.toRows([...saved, { name: 'late', bar: 41, beat: 1 }, { name: 'twin', bar: 13, beat: 1 }, { name: ' ', bar: 9, beat: 1 }, { name: 'odd', bar: 8, beat: 5 }]);
  const bad = Object.values(R.sectionProblems(rows, facts)).join(' ');
  assert.match(bad, /stops at bar 42/); assert.match(bad, /chorus starts there too/); assert.match(bad, /name/); assert.match(bad, /4 beats/);
  assert.deepEqual(R.sectionProblems(R.toRows(saved), facts), {});
});

test('the same name is one part, and a near miss is pointed out', () => {
  const rows = R.toRows([{ name: 'chorus', bar: 1 }, { name: 'chorus', bar: 9 }, { name: 'Chorus ', bar: 17 }, { name: 'verse-2', bar: 25 }, { name: 'verse-1', bar: 33 }]);
  assert.match(R.nameNote(rows[0], rows), /Used 2 times.*exactly the same/);
  assert.match(R.nameNote(rows[2], rows), /another part/);
  assert.equal(R.nameNote(rows[3], rows), '');
  assert.match(R.drumSettings({ hats: 'run', backbeat: 'sidestick', voicing: {} }), /backbeat.*hi-hat/);
  assert.equal(R.drumSettings({ name: 'x' }), '');
});

test('the facts form says what a new count-in costs before it is saved', async () => {
  const { installDom } = await import('./dom-stub.mjs');
  const { drafts } = await import('../lib/drafts.js');
  const { render } = await import('../cards/facts.js');
  const el = installDom(); const page = { ...song(), ref: 'a/01-b', version: 'v', sections: [] };
  render(el, page.pieces[0], page, { drafts, api: async () => ({}), refresh() {} });
  const input = el.querySelector('#fact-count_in_bars');
  input.value = 'x'; input.listeners.input[0]();
  assert.doesNotMatch(el.textContent, /If you save this/);
  input.value = '3'; input.listeners.input[0]();
  assert.match(el.textContent, /If you save this:.*2\.0 seconds too early/);
  drafts.clear('a/01-b.facts');
});

test('tempo and bar 1 are measured on the original; the backing track only where it is the song', async () => {
  const { theSound, soundFor } = await import('../editors/arrangement.js');
  const { createState } = await import('./dev-fixtures.mjs');
  const page = createState().page('tutti-in-fila/09-manlio');
  const out = (path, clock) => ({ path, label: path, kind: 'audio', sha256: path, clock });
  const song = (onClick, ...outputs) => ({ ...page, recording: null, on_click: { path: onClick, why: onClick ? '' : 'Not lined up.' }, pieces: [{ key: 'facts', outputs }] });
  const base = out('render/manlio.wav', 'show'); const rec = out('source/a.wav', 'recording'); const vox = out('stems/vocals.wav', 'recording');
  const lined = out('practice/original-aligned.wav', 'base');
  assert.equal(theSound(song(lined.path, vox, base, rec, lined)).path, 'source/a.wav');
  assert.equal(theSound(song(base.path, vox, base)).path, base.path);
  assert.equal(theSound(song(null, vox, base)), null);
  // Sections and the last bar are judged against the grid: what is on the click, or nothing.
  for (const tab of ['sections', 'last']) {
    assert.equal(soundFor(song(lined.path, rec, lined), tab).path, lined.path);
    assert.equal(soundFor(song(null, rec, lined), tab), null);
  }
  assert.equal(soundFor(song(lined.path, rec, lined), 'bar1').path, 'source/a.wav');
});
