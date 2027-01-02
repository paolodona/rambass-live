import test from 'node:test';
import assert from 'node:assert/strict';
import { DrumModel, key, cells, dueAt, sayBeat, bandNotice, gridRows, FRAME } from '../editors/drums-model.js';
import { audible, roundLength, onOneClock, DrumPlayer } from '../editors/drums-player.js';
import { DRUMS, renderVoice, gainOf, drumName, inOrder, chokes, Kit } from '../lib/kit.js';

const bars = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => ({ bar: from + i, start: (from + i - 1) * 2, beats: 4, beat_seconds: 0.5 }));
const section = (name, bar, beat, end_bar, end_beat, hits = [], more = {}) => ({ name, bar, beat, end_bar, end_beat, start: (bar - 1) * 2 + (beat - 1) * 0.5,
  duration: (end_bar - bar) * 2 + (end_beat - beat) * 0.5, marked: true, hats: '', voicing: {}, backbeat: '', bars: bars(bar, end_beat > 1 ? end_bar : end_bar - 1), hits, clips: {}, ...more });
const page = () => ({ version: 'v1', sections: [
  section('verse', 1, 1, 3, 1, [[1, 1, 'kick', 100], [1, 2, 'snare', 90], [2, 1, 'kick', 100], [2, 4.667, 'hihat_open', 80]]),
  section('chorus', 3, 1, 5, 3, [[3, 1, 'crash', 110]]),
  section('verse', 5, 3, 7, 3, [[5, 3, 'kick', 100], [6, 3, 'kick', 100]]),
  section('chorus', 7, 3, 8, 1, []),
] });
const one = (m, i) => m.sections[i];

test('a hit is added, taken out and made louder, and taking it back leaves nothing', () => {
  const m = new DrumModel(page()); const s = one(m, 0);
  m.set(s, { bar: 1, beat: 3, drum: 'kick' }, 77);
  m.set(s, { bar: 1, beat: 1, drum: 'kick' }, 0);
  m.set(s, { bar: 1, beat: 2, drum: 'snare' }, 40);
  assert.deepEqual(m.edits(), [
    { kind: 'missing-hit', bar: 1, beat: 3, instrument: 'kick', velocity: 77 },
    { kind: 'extra-hit', bar: 1, beat: 1, instrument: 'kick' },
    { kind: 'velocity', bar: 1, beat: 2, instrument: 'snare', velocity: 40 }]);
  assert.deepEqual(m.hits(s, { gone: true }).map((x) => x.state), ['gone', 'louder', 'new', '', '']);
  m.set(s, { bar: 1, beat: 3, drum: 'kick' }, 0);
  m.set(s, { bar: 1, beat: 1, drum: 'kick' }, 100);
  m.set(s, { bar: 1, beat: 2, drum: 'snare' }, 90);
  assert.equal(m.dirty, false);
  assert.deepEqual(m.edits(), []);
});

test('the wrong drum is one change, also when somebody changes it twice or back', () => {
  const m = new DrumModel(page()); const s = one(m, 0); const at = { bar: 2, beat: 4.667 };
  m.swap(s, { ...at, drum: 'hihat_open' }, 'crash');
  m.swap(s, { ...at, drum: 'crash' }, 'china');
  assert.deepEqual(m.edits(), [{ kind: 'swap-hit', ...at, instrument: 'hihat_open', swap_to: 'china', velocity: 96 }]);
  m.swap(s, { ...at, drum: 'china' }, 'hihat_open');
  assert.equal(m.dirty, false);
  // A hit somebody just added has nothing to replace.
  m.set(s, { bar: 1, beat: 4, drum: 'tom_mid' }, 80); m.swap(s, { bar: 1, beat: 4, drum: 'tom_mid' }, 'tom_low');
  assert.deepEqual(m.edits().map((e) => [e.kind, e.instrument]), [['missing-hit', 'tom_low']]);
});

test('sections of one name change together, counted from where each starts', () => {
  const m = new DrumModel(page()); const s = one(m, 0);
  assert.deepEqual(m.twins(s).map((x) => x.bar), [5]);
  m.set(s, { bar: 1, beat: 3.333, drum: 'kick' }, 90, m.twins(s));
  assert.deepEqual(m.edits().map((e) => [e.bar, e.beat]), [[1, 3.333], [6, 1.333]]);
  // Past the end of the shorter one there is nothing to change.
  const chorus = one(m, 1);
  assert.equal(m.across(chorus, one(m, 3), 4, 1), null);
  assert.deepEqual(m.across(chorus, one(m, 3), 3, 2), { bar: 7, beat: 4 });
});

test('a bar and a section are copied whole, and nothing outside is touched', () => {
  const m = new DrumModel(page()); const s = one(m, 0);
  m.copyBar(s, 1, [2]);
  assert.deepEqual(m.hits(s).map((x) => [x.bar, x.beat, x.drum, x.loud]), [[1, 1, 'kick', 100], [1, 2, 'snare', 90], [2, 1, 'kick', 100], [2, 2, 'snare', 90]]);
  m.undo();
  m.copySection(s, [one(m, 2)]);
  assert.deepEqual(m.hits(one(m, 2)).map((x) => [x.bar, x.beat, x.drum]), [[5, 3, 'kick'], [5, 4, 'snare'], [6, 3, 'kick'], [7, 2.667, 'hihat_open']]);
  assert.deepEqual(m.hits(one(m, 1)).length, 1);
  m.empty(s); assert.equal(m.hits(s).length, 0);
});

test('copying and emptying reach the sections of the same name too', () => {
  const m = new DrumModel(page()); const s = one(m, 0); const twin = m.twins(s)[0]; const other = one(m, 1);
  const rest = m.hits(other).length;
  m.set(s, { bar: 1, beat: 3, drum: 'kick' }, 77, [twin]);
  m.copyBar(s, 1, [2], [twin]);
  const from = (x) => m.hits(x).filter((h) => m.across(x, s, h.bar, h.beat)).map((h) => { const at = m.across(x, s, h.bar, h.beat); return [at.bar, at.beat, h.drum, h.loud]; });
  const bar = (list, n) => list.filter(([b]) => b === n);
  assert.deepEqual(bar(from(twin), 2), bar(from(s), 2)); assert.ok(bar(from(s), 2).length > 0);
  m.empty(s, [twin]); assert.equal(m.hits(s).length + m.hits(twin).length, 0);
  assert.equal(m.hits(other).length, rest);
});

test('a bar is copied to any bar of the song, in another section too', () => {
  const m = new DrumModel(page());
  const all = () => m.sections.flatMap((x) => m.hits(x)).map((x) => [x.bar, x.beat, x.drum]);
  const bar = (n) => all().filter(([b]) => b === n).map(([, beat, drum]) => [beat, drum]);
  m.set(one(m, 1), { bar: 4, beat: 3, drum: 'china' }, 90);
  const before = all();
  const got = m.copyBarTo(1, 4);
  assert.deepEqual(bar(4), [[1, 'kick'], [2, 'snare']]);
  assert.deepEqual(all().filter(([b]) => b !== 4), before.filter(([b]) => b !== 4));
  assert.deepEqual(got.also, []);
  m.undo(); assert.deepEqual(all(), before);
  // A bar two sections share gets it in both halves.
  m.copyBarTo(1, 5);
  assert.deepEqual(bar(5), [[1, 'kick'], [2, 'snare']]);
});

test('a bar copied into a section goes to the sections of its name too, when they change together', () => {
  const m = new DrumModel(page());
  const got = m.copyBarTo(3, 6, { together: true });   // the second verse, 2 beats into its first bar
  assert.deepEqual(got.also.map((x) => x.bar), [1]);
  const hits = (i) => m.hits(one(m, i)).map((x) => [x.bar, x.beat, x.drum]);
  assert.deepEqual(hits(2), [[5, 3, 'kick'], [6, 1, 'crash']]);
  // The same place, counted from where the other one starts.
  assert.deepEqual(hits(0), [[1, 1, 'kick'], [1, 2, 'snare'], [1, 3, 'crash'], [2, 4.667, 'hihat_open']]);
  const alone = new DrumModel(page());
  assert.deepEqual(alone.copyBarTo(3, 6).also, []);
  assert.equal(alone.changes(one(alone, 0)), 0);
});

test('undo and redo go through every kind of change', () => {
  const m = new DrumModel(page()); const s = one(m, 0);
  m.set(s, { bar: 1, beat: 3, drum: 'kick' }, 77);
  m.setPart(s, { hats: 'run' }, m.twins(s));
  assert.deepEqual(m.partList(), [{ bar: 1, beat: 1, hats: 'run' }, { bar: 5, beat: 3, hats: 'run' }]);
  assert.equal(m.part(s).hats, 'run');
  assert.ok(m.undo()); assert.deepEqual(m.partList(), []); assert.equal(m.changes(), 1);
  assert.ok(m.undo()); assert.equal(m.dirty, false); assert.equal(m.undo(), false);
  m.redo(); m.redo(); assert.equal(m.changes(), 3);
  assert.ok(m.undo()); m.swap(s, { bar: 1, beat: 1, drum: 'kick' }, 'tom_low');
  assert.equal(m.changes(), 2, 'another drum for a hit is one change, not two'); assert.equal(m.changes(s), 2);
  m.undo(); m.redo();
  m.setPart(s, { hats: '' }, m.twins(s)); assert.deepEqual(m.partList(), []);
});

test("somebody else's newer version keeps the changes that are still changes", () => {
  const m = new DrumModel(page()); const s = one(m, 0);
  m.set(s, { bar: 1, beat: 3, drum: 'kick' }, 77); m.set(s, { bar: 1, beat: 1, drum: 'kick' }, 0);
  const newer = page(); newer.version = 'v2';
  newer.sections[0].hits = [[1, 2, 'snare', 90], [1, 4, 'cowbell', 60]];
  m.setPage(newer);
  assert.deepEqual(m.edits().map((e) => [e.kind, e.beat]), [['missing-hit', 3]]);
  assert.equal(m.loud(key(1, 4, 'cowbell')), 60);
  // And from a draft, in another visit.
  const again = new DrumModel(newer, JSON.parse(JSON.stringify(m.snapshot())));
  assert.deepEqual(again.edits(), m.edits());
});

test('a look at other section settings does not count as saved', () => {
  const m = new DrumModel(page()); m.setPart(one(m, 0), { hats: 'run' });
  const seen = page(); seen.sections[0].hats = 'run'; seen.sections[0].hits.push([1, 1.333, 'hihat_closed', 80]);
  m.setPage(seen, { preview: true });
  assert.equal(m.loud(key(1, 1.333, 'hihat_closed')), 80);
  assert.deepEqual(m.partList(), [{ bar: 1, beat: 1, hats: 'run' }]);
});

test('the grid has a place for each step of the song, also in half bars', () => {
  const s = section('x', 5, 3, 7, 3);
  const c = cells(s, 3);
  assert.equal(c.length, 24);
  assert.deepEqual([c[0].bar, c[0].beat, c[0].at], [5, 3, 0]);
  assert.deepEqual([c.at(-1).bar, c.at(-1).beat], [7, 2.667]);
  assert.ok(Math.abs(dueAt(s, 6, 1.333) - 1.1665) < 0.001);
  assert.equal(sayBeat(2.667, 3), 'beat 2, third triplet'); assert.equal(sayBeat(2.5, 4), 'beat 2 and'); assert.equal(sayBeat(3, 4), 'beat 3');
});

// ── what is heard ──────────────────────────────────────────────────────
test('each side has its own band, and never the other one', () => {
  const on = (how) => Object.entries(audible(how)).filter(([, v]) => v > 0).map(([k]) => k).sort();
  assert.deepEqual(on({ side: 'original', band: true, click: true }), ['ref', 'ref-band']);
  assert.deepEqual(on({ side: 'new', band: true }), ['cand-band', 'kit']);
  assert.deepEqual(on({ side: 'new', band: true, studio: true, click: true }), ['cand', 'cand-band', 'click']);
  assert.deepEqual(on({ side: 'original' }), ['ref']);
  const s = { duration: 8, original: { duration: 8.2 } };
  assert.deepEqual([roundLength(s, 'original'), roundLength(s, 'new'), roundLength({ duration: 8 }, 'original')], [8.2, 8, 8]);
});

class FakeContext {
  constructor() { this.currentTime = 0; this.sampleRate = 8000; this.started = []; this.destination = {}; FakeContext.last = this; }
  #node(more = {}) { const p = () => ({ value: 1, setTargetAtTime(v) { this.value = v; } }); return { gain: p(), threshold: p(), ratio: p(), attack: p(), release: p(), connect() {}, disconnect() {}, ...more }; }
  createGain() { return this.#node(); } createDynamicsCompressor() { return this.#node(); }
  createBuffer(_, n) { const data = new Float32Array(n); return { getChannelData: () => data }; }
  createBufferSource() { const s = this.#node({ stops: 0, start: (at, offset = 0) => { s.at = at; s.offset = offset; this.started.push(s); }, stop: () => { s.stops += 1; } }); return s; }
  async decodeAudioData() { return { clip: true }; }
  async resume() {} async close() {}
}
test('lined up with the click, the original goes round as long as the new part', () => {
  // The server cuts the stretched original at the grid's times (review.GRID_CLOCK): one length.
  const s = { duration: 8, original: { start: 4, duration: 8, approximate: false, clock: 'grid' } };
  assert.equal(roundLength(s, 'original'), roundLength(s, 'new'));
  assert.ok(onOneClock(s));
  assert.ok(!onOneClock({ duration: 8, original: { duration: 8.2 } }));
});

test('switching sides mutes and starts nothing again; a new hit is heard the next time round', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(new Uint8Array(4)));
  const s = section('x', 1, 1, 2, 1, [], { clips: { ref: 'a', 'ref-band': 'b', 'cand-band': 'c' }, original: { duration: 2.1 } });
  const hits = [{ at: 0, drum: 'kick', loud: 100 }];
  const p = new DrumPlayer('a/b', { hits: () => hits, clicks: () => [], Context: FakeContext });
  await p.play(s);
  const ctx = FakeContext.last; const clips = () => ctx.started.filter((x) => x.buffer.clip);
  assert.equal(clips().length, 3);
  assert.equal(new Set(clips().map((x) => x.at)).size, 1);
  p.set({ side: 'original' });
  assert.deepEqual([p.gains.kit.gain.value, p.gains.ref.gain.value, p.gains['ref-band'].gain.value, p.gains['cand-band'].gain.value], [0, 1, 0.5, 0]);
  assert.equal(clips().length, 3); assert.ok(clips().every((x) => x.stops === 1));  // the end it was given
  hits.push({ at: 0.5, drum: 'snare', loud: 90 });
  const kitSounds = () => ctx.started.filter((x) => !x.buffer.clip).length;
  const before = kitSounds(); ctx.currentTime = 0.5;
  await new Promise((r) => setTimeout(r, 90));
  assert.equal(kitSounds(), before + 1);
  ctx.currentTime = 2.0;
  await new Promise((r) => setTimeout(r, 90));
  assert.equal(clips().length, 6);   // and round again, together
  assert.equal(new Set(clips().slice(3).map((x) => x.at.toFixed(4))).size, 1);
  p.close();
});

// ── the kit ────────────────────────────────────────────────────────────
const CANONICAL = ['kick', 'kick_alt', 'snare', 'snare_electric', 'sidestick', 'clap', 'hihat_closed', 'hihat_pedal', 'hihat_open', 'tom_low', 'tom_low_mid', 'tom_mid', 'tom_high_mid', 'tom_high', 'tom_highest', 'crash', 'crash_2', 'crash_choke', 'ride', 'ride_2', 'ride_bell', 'china', 'china_choke', 'splash', 'tambourine', 'cowbell'];
test('every drum has a name and a sound of its own, the same each time', () => {
  assert.deepEqual(DRUMS.map(([n]) => n).sort(), [...CANONICAL].sort());
  const seen = new Set();
  for (const name of CANONICAL) {
    const a = renderVoice(name, 22050); const b = renderVoice(name, 22050);
    const top = a.reduce((m, x) => Math.max(m, Math.abs(x)), 0);
    assert.ok(a.every(Number.isFinite), name); assert.ok(top > 0.2 && top <= 1.001, `${name} ${top}`);
    assert.deepEqual(a.slice(0, 200), b.slice(0, 200)); assert.ok(Math.abs(a.at(-1)) < 0.01, name);
    seen.add(a.slice(0, 400).join());
  }
  assert.equal(seen.size, CANONICAL.length);
  assert.equal(drumName('sidestick'), 'Side-stick'); assert.equal(drumName('note22'), 'Unknown, note 22');
  assert.deepEqual(inOrder(['kick', 'note22', 'crash', 'snare']), ['crash', 'snare', 'kick', 'note22']);
  assert.ok(gainOf(127) === 1 && gainOf(64) < 0.4 && gainOf(20) > 0);
});
/** How much of a sound is above `hz`, by a plain one-pole split. */
const bright = (name) => { const a = renderVoice(name, 44100); let low = 0; let hi = 0; let all = 0; for (const x of a) { low += 0.2 * (x - low); hi += (x - low) ** 2; all += x * x; } return hi / all; };
test('a kick is low, a hat is high, an open hat rings, and a foot closes it', () => {
  assert.ok(bright('kick') < 0.1); assert.ok(bright('hihat_closed') > 0.6); assert.ok(bright('snare') > bright('tom_low'));
  assert.ok(renderVoice('hihat_open').length > 5 * renderVoice('hihat_closed').length);
  assert.ok(renderVoice('crash').length > renderVoice('crash_choke').length * 3);
  assert.deepEqual(chokes('hihat_pedal'), ['hihat_open']); assert.deepEqual(chokes('kick'), []);
  const ctx = new FakeContext(); const kit = new Kit(ctx, {});
  kit.play('hihat_open', 0); kit.play('kick', 0.1); assert.ok(ctx.started.every((s) => s.stops === 0));
  kit.play('hihat_closed', 0.2);
  assert.deepEqual(ctx.started.map((s) => s.stops), [1, 0, 0]);
});

test('playing from a place in the section starts every recording there, and loops the whole of it', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(new Uint8Array(4)));
  const s = { bar: 1, beat: 1, duration: 4, clips: { ref: 'r9', 'ref-band': 'rb9', 'cand-band': 'cb9' }, original: { duration: 4 } };
  const hits = [{ at: 0, drum: 'kick', loud: 100 }, { at: 3, drum: 'snare', loud: 100 }];
  const p = new DrumPlayer('a/b', { hits: () => hits, clicks: () => [], Context: FakeContext });
  await p.play(s, 0.75);
  const ctx = FakeContext.last; const clips = ctx.started.filter((x) => x.buffer.clip);
  assert.ok(clips.length === 3 && clips.every((x) => x.offset === 3));
  assert.ok(Math.abs(p.where() - 0.75) < 0.05, `the line stands where it was asked to, not ${p.where()}`);
  p.stop();
});

test('a hit is moved as one thing, keeping how loud it was, and moving it back leaves nothing', () => {
  const m = new DrumModel(page()); const s = one(m, 0);
  m.move(s, { bar: 1, beat: 2, drum: 'snare' }, { bar: 1, beat: 2.25 });
  assert.deepEqual(m.edits(), [
    { kind: 'extra-hit', bar: 1, beat: 2, instrument: 'snare' },
    { kind: 'missing-hit', bar: 1, beat: 2.25, instrument: 'snare', velocity: 90 }]);
  m.move(s, { bar: 1, beat: 2.25, drum: 'snare' }, { bar: 1, beat: 2 });
  assert.equal(m.dirty, false);
});

test('the kit plays a recording of the drum once it has one, a harder one for a harder hit', async (t) => {
  const files = { 'kit.json': { credit: 'x', drums: { kick: [{ file: 'soft', upto: 63 }, { file: 'hard', upto: 127 }] } } };
  t.mock.method(globalThis, 'fetch', async (url) => {
    const name = String(url).split('/').pop();
    return new Response(files[name] ? JSON.stringify(files[name]) : name);
  });
  const ctx = new FakeContext(); ctx.decodeAudioData = async (data) => ({ clip: new TextDecoder().decode(data) });
  const kit = new Kit(ctx, {});
  assert.equal(await kit.load(), 'x');
  kit.play('kick', 0, 30); kit.play('kick', 0, 120); kit.play('cowbell', 0, 100);
  assert.deepEqual(ctx.started.map((s) => s.buffer.clip), ['soft', 'hard', undefined]);
});

test('without the recordings the kit goes on with its own sounds', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response('', { status: 404 }));
  const kit = new Kit(new FakeContext(), {});
  assert.equal(await kit.load(), '');
  assert.ok(kit.play('kick', 0, 100).source.buffer.getChannelData);
});

test('the band notice: one button per job, and a sentence even when there is no button', () => {
  const band = (kind, state = 'missing') => ({ state, kind, why: 'w', params: {} });
  assert.equal(bandNotice({ start: 'recording', band: band(null, 'current') }), null);
  assert.equal(bandNotice({ start: 'recording', band: band('align_warp', 'n/a') }), null);
  assert.equal(bandNotice({ start: 'empty', band: band('align_fit') }), null);
  assert.deepEqual(bandNotice({ start: 'recording', band: band('align_fit') }), { why: 'w', kind: 'align_fit', params: {} });
  // The transcription measured bar 1 from this very stem and could not: nothing to press, but
  // the page still says why the band is silent and who can put it right.
  assert.deepEqual(bandNotice({ start: 'recording', band: band(null) }), { why: 'w', kind: null, params: {} });
  // The tempo notice already offers to write the drums out again: not a second button for it.
  assert.deepEqual(bandNotice({ start: 'recording', take_behind: true, band: band('drums_transcribe') }), { why: 'w', kind: null, params: {} });
  assert.equal(bandNotice({ start: 'recording', take_behind: false, band: band('drums_transcribe') }).kind, 'drums_transcribe');
});

test('the whole kit gives every drum the site can write its own row', () => {
  const always = ['crash', 'hihat_open', 'hihat_closed', 'snare', 'kick'];
  const here = new Set(['kick', 'snare']);                             // this section
  const song = new Set(['kick', 'snare', 'tom_low', 'note31']);       // the whole part
  const rows = (show) => gridRows(show, { always, here, song, kit: CANONICAL });
  assert.deepEqual(rows(''), inOrder(always));
  assert.deepEqual(rows('song'), inOrder([...always, 'tom_low', 'note31']));
  assert.deepEqual(rows('kit'), inOrder([...CANONICAL, 'note31']), 'and what the song already has');
  assert.deepEqual(rows('kit').slice(0, 3), ['crash', 'crash_2', 'crash_choke'], 'as a part is written, top to bottom');
});

test('the grid comes straight after the play buttons, and the words come below it', () => {
  // With the help, the sounds credit and the bars to keep above the grid, a laptop screen could not
  // show the waveform and the play buttons at once.
  const at = (name) => FRAME.indexOf(name);
  assert.equal(at('grid'), at('play') + 1);
  for (const below of ['same', 'keep', 'help']) assert.ok(at(below) > at('grid'), below);
  // What was just done is said by the Save button, which never leaves the screen.
  assert.ok(!FRAME.includes('status'));
});

test('the studio kit is taken before the downloaded one, played at the strength it was recorded at', async (t) => {
  const site = { recorded: true, credit: 'studio', drums: { kick: [{ file: 'k', upto: 127, at: 80 }], tom_high: [{ file: 't', upto: 127, at: 80 }] } };
  const asked = [];
  t.mock.method(globalThis, 'fetch', async (url) => {
    asked.push(String(url));
    const name = String(url).split('/').pop();
    return new Response(name === 'kit.json' ? JSON.stringify(site) : name);
  });
  const ctx = new FakeContext(); ctx.decodeAudioData = async () => ({});
  const kit = new Kit(ctx, {});
  assert.equal(await kit.load(), 'studio');
  assert.equal(kit.recorded, true);
  assert.match(asked[0], /api\/v1\/kit\/kit\.json$/);
  const same = kit.play('kick', 0, 80); const harder = kit.play('kick', 0, 100);
  assert.equal(same.gain.gain.value, 1);
  assert.equal(harder.gain.gain.value, gainOf(100) / gainOf(80));
  // Every tom was recorded off the real kit: none is played faster to pass for a higher one.
  assert.equal(kit.play('tom_high', 0, 80).source.playbackRate?.value ?? 1, 1);
});

// Measured 2026-12-31 on the band's recorded kit, loudest 50 ms of the hardest hit: kick -7 dB,
// snare -13, crash -32, ride bell -37. 150% on the slider is +3.5 dB, so the bell could not be heard.
const tone = (db) => { const data = new Float32Array(800).fill(10 ** (db / 20)); return { getChannelData: () => data }; };
/** A kit whose files are named by how loud they are, in dB. */
async function kitOf(t, drums, recorded = true) {
  t.mock.method(globalThis, 'fetch', async (url) => {
    const name = String(url).split('/').pop();
    return new Response(name === 'kit.json' ? JSON.stringify({ recorded, credit: 'x', drums }) : name);
  });
  const ctx = new FakeContext(); ctx.decodeAudioData = async (data) => tone(Number(new TextDecoder().decode(data)));
  const kit = new Kit(ctx, {}); await kit.load();
  return (drum, velocity) => 20 * Math.log10(kit.play(drum, 0, velocity).gain.gain.value);
}
const near = (got, want, what) => assert.ok(Math.abs(got - want) < 0.05, `${what}: ${got} dB, not ${want}`);

test('a drum the studio kit plays too quietly to hear on the grid is brought up, as a whole', async (t) => {
  const gain = await kitOf(t, { ride_bell: [{ file: '-47', upto: 92, at: 80 }, { file: '-37', upto: 127, at: 105 }],
    kick: [{ file: '-7', upto: 127, at: 105 }] });
  near(gain('ride_bell', 105), 21, 'the hardest bell reaches -16 dB');
  near(gain('ride_bell', 80), 21, 'and the softer recording keeps its distance under it');
  near(gain('kick', 105), 0, 'what is loud enough is left alone');
});

test('near silence is not turned into noise, and the other kits are left as they are', async (t) => {
  const studio = await kitOf(t, { tom_highest: [{ file: '-55', upto: 127, at: 80 }] });
  near(studio('tom_highest', 80), 24, 'no more than 24 dB');
  t.mock.restoreAll();
  const downloaded = await kitOf(t, { ride_bell: [{ file: '-37', upto: 127, at: 80 }] }, false);
  near(downloaded('ride_bell', 80), 0, 'already levelled');
});

test('with no studio kit on the site the downloaded one is used', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (String(url).includes('/api/v1/kit/')) return new Response('', { status: 404 });
    const name = String(url).split('/').pop();
    return new Response(name === 'kit.json' ? JSON.stringify({ credit: 'downloaded', drums: { kick: [{ file: 'k', upto: 127 }] } }) : name);
  });
  const ctx = new FakeContext(); ctx.decodeAudioData = async () => ({});
  const kit = new Kit(ctx, {});
  assert.equal(await kit.load(), 'downloaded');
  assert.equal(kit.recorded, false);
  assert.equal(kit.play('kick', 0, 80).gain.gain.value, gainOf(80));
});

test('one volume turns all the new drums, at once, and leaves the band and the click', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(new Uint8Array(4)));
  class Wired extends FakeContext {
    createGain() { const g = super.createGain(); g.into = []; g.connect = (to) => g.into.push(to); return g; }
  }
  const p = new DrumPlayer('a/b', { hits: () => [], clicks: () => [], Context: Wired });
  p.levels.master = 0.5;                                     // set before anything has sounded
  await p.load(section('x', 1, 1, 2, 1, [], { clips: {} }));
  assert.equal(p.master.gain.value, 0.5);
  for (const drums of [p.gains.kit, p.gains.cand, p.direct]) assert.deepEqual(drums.into, [p.master]);
  for (const other of [p.gains['ref-band'], p.gains['cand-band'], p.gains.click, p.gains.ref]) assert.ok(!other.into.includes(p.master));
  p.levels.master = 1.3; p.level();
  assert.equal(p.master.gain.value, 1.3);                    // what rings changes too
  delete p.levels.master; p.level();
  assert.equal(p.master.gain.value, 1);
  p.close();
});

test('"All" is the whole song as one long section: every bar once, every hit, its own recording', () => {
  const m = new DrumModel({ ...page(), whole: { clips: { ref: 'w' } } });
  const all = m.whole();
  assert.equal(all.all, true);
  assert.deepEqual([all.bar, all.beat, all.end_bar, all.end_beat], [1, 1, 8, 1]);
  assert.equal(all.duration, 14);
  // A section starting in the middle of a bar shares it with the one before: listed once.
  assert.deepEqual(all.bars.map((b) => b.bar), [1, 2, 3, 4, 5, 6, 7]);
  assert.equal(m.hits(all).length, m.sections.flatMap((s) => m.hits(s)).length);
  assert.deepEqual(all.clips, { ref: 'w' });
  assert.equal(m.whole(), all);                       // made once until the part changes
  m.setPage(page(), { preview: true });
  assert.notEqual(m.whole(), all);
});

test('a change made in "All" belongs to the section it falls in, and to the ones named like it', () => {
  const m = new DrumModel(page());
  const home = m.home(2, 3);
  assert.equal(home, m.sections[0]);
  m.set(home, { bar: 2, beat: 3, drum: 'kick' }, 90, m.twins(home));
  assert.equal(m.hits(m.whole()).filter((x) => x.state === 'new').length, 2);   // both verses
  assert.equal(m.home(5, 3), m.sections[2]);
  assert.equal(m.home(40, 1), undefined);
});

test('the whole song is asked for as one recording', () => {
  const p = new DrumPlayer('a/b', { hits: () => [], clicks: () => [], Context: FakeContext });
  const whole = { bar: 1, beat: 1, all: true, clips: { ref: 'w' } };
  assert.match(p.url(whole, 'ref'), /side=ref&bar=1&beat=1&whole=1&v=w$/);
  assert.doesNotMatch(p.url({ ...whole, all: false }, 'ref'), /whole/);
  p.close();
});

test('what the player is told to hit, in seconds from the start of a section or of "All"', () => {
  const m = new DrumModel(page());
  for (const s of [m.sections[1], m.whole()]) {
    const due = m.due(s);
    assert.equal(due.length, m.hits(s).length);
    assert.ok(due.every((x) => x.at >= -0.001 && x.at < s.duration && x.drum && x.loud > 0), s.name);
  }
});

test('each kit recording has its own word, and the words change half way between two', async () => {
  const { loudness } = await import('../editors/drums-grid.js');
  assert.deepEqual([30, 55, 80, 105, 127].map(loudness), ['very soft', 'soft', 'normal', 'loud', 'very loud']);
  assert.deepEqual([42, 43, 67, 68, 92, 93, 116, 117].map(loudness), ['very soft', 'soft', 'soft', 'normal', 'normal', 'loud', 'loud', 'very loud']);
});
