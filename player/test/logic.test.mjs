import test from 'node:test';
import assert from 'node:assert/strict';
import { ended, press, resume, start } from '../lib/machine.js';
import { footswitch, learn, meaning } from '../lib/footswitch.js';
import { assign } from '../lib/screens.js';
import { gains, measure } from '../lib/loudness.js';
import { follower, soundAt, whereIs } from '../lib/clock.js';
import { change, number, select, where, WHERE } from '../lib/pedal.js';

const SONGS = [{ title: 'a' }, { title: 'b', run_on: true }, { title: 'c' }, { title: 'sung', silent: true }, { title: 'last' }];
const run = (state, ...steps) => steps.reduce((s, [what, now, n]) => (what === 'ended' ? ended(s, now).state : press(s, what, now, n).state), state);

// ── the show ─────────────────────────────────────────────────────────────
test('a tap starts a song, a tap while it plays does nothing, and the end waits for the next tap', () => {
  let s = press(start(SONGS), 'go', 0); assert.equal(s.act, 'play');
  assert.equal(press(s.state, 'go', 60_000).act, null, 'a stray foot cannot stop a song');
  s = ended(s.state, 200_000).state;
  assert.deepEqual([s.index, s.phase], [1, 'waiting']);
  assert.equal(press(s, 'go', 200_300).act, null, 'the same foot a moment later');
  assert.equal(press(s, 'go', 201_000).act, 'play');
});

test('a stopped song waits to be played again, it does not move on', () => {
  const s = run(start(SONGS), ['go', 0], ['stop', 5000], ['ended', 6500]);
  assert.deepEqual([s.index, s.phase], [0, 'waiting']);
});

test('a song that runs on is followed at once, without a tap', () => {
  const s = run(start(SONGS, 1), ['go', 0], ['ended', 9000]);
  assert.deepEqual([s.index, s.phase], [2, 'playing']);
});

test('a song without sound is ended by a tap, and the last song ends the show', () => {
  let s = run(start(SONGS, 3), ['go', 0]); const next = press(s, 'go', 9000);
  assert.deepEqual([next.state.index, next.state.phase, next.act], [4, 'waiting', 'select']);
  s = run(next.state, ['go', 10_000], ['ended', 99_000]);
  assert.equal(s.phase, 'over');
  assert.equal(press(s, 'go', 200_000).act, null);
  assert.deepEqual([press(s, 'back', 200_000).state.index, press(s, 'back', 200_000).state.phase], [4, 'waiting']);
});

test('nothing chooses another song while one plays', () => {
  const s = run(start(SONGS, 1), ['go', 0]);
  for (const what of ['back', 'next', 'choose']) assert.equal(press(s, what, 5000, 3).state, s);
  assert.equal(run(start(SONGS), ['choose', 0, 99]).index, 0);
  assert.equal(press(start([]), 'go', 0).act, null);
});

test('after a crash it goes on where the band is, after a power cut it waits', () => {
  const saved = { index: 2, phase: 'playing', at: 30, wall: 1000 };
  assert.deepEqual(resume(saved, SONGS, 4500), { index: 2, at: 33.5 });
  assert.deepEqual(resume(saved, SONGS, 120_000), { index: 2, at: null });
  assert.deepEqual(resume({ ...saved, phase: 'waiting' }, SONGS, 2000), { index: 2, at: null });
  assert.deepEqual(resume(saved, SONGS, 500), { index: 2, at: null }, 'the clock was set back');
  assert.deepEqual(resume(undefined, SONGS, 0), { index: 0, at: null });
});

// ── the foot ─────────────────────────────────────────────────────────────
const down = [0xb0, 80, 127]; const up = [0xb0, 80, 0];
test('a tap is known when the foot lets go, a hold as soon as it is one', () => {
  const f = footswitch({ key: 'cc 80 ch 1', release: true });
  assert.equal(f.feed(down, 0), null); assert.equal(f.tick(1000), null); assert.equal(f.feed(up, 200), 'tap');
  f.feed(down, 1000); assert.equal(f.tick(2600), 'hold'); assert.equal(f.tick(2700), null); assert.equal(f.feed(up, 3000), null);
  assert.equal(f.feed([0xb0, 81, 127], 5000), null, 'another switch');
  assert.equal(f.feed([0xb1, 80, 127], 5000), null, 'another channel');
});

test('learning hears whether the switch also says when it is let go', () => {
  assert.equal(learn([{ bytes: [0xf8], at: 0 }]), null);
  assert.deepEqual(learn([{ bytes: down, at: 0 }, { bytes: up, at: 90 }]), { key: 'cc 80 ch 1', release: true });
  const once = learn([{ bytes: [0xc0, 5], at: 0 }]);
  assert.deepEqual(once, { key: 'program 5 ch 1', release: false });
  assert.equal(footswitch(once).feed([0xc0, 5], 0), 'tap');
  assert.deepEqual(['tap', 'hold'].map((g) => meaning(g, 'playing')), ['go', 'stop']);
  assert.equal(meaning('hold', 'waiting'), 'back');
});

// ── the screens ──────────────────────────────────────────────────────────
const A = { id: 1, label: 'Prompter', width: 1920, height: 1080 }; const B = { id: 2, label: 'LED', width: 1280, height: 720 };
test('each picture has its own screen, and an unplugged one never covers the other', () => {
  const wanted = { prompter: A, wall: B };
  assert.deepEqual(assign([A, B], wanted, 1), { prompter: A, wall: B });
  assert.deepEqual(assign([A], wanted, 1), { prompter: A, wall: null });
  assert.deepEqual(assign([B], wanted, 2), { prompter: null, wall: B });
  const again = { ...B, id: 77 };
  assert.deepEqual(assign([again, A], wanted, 77), { prompter: A, wall: again }, 'a new id after the cable was out');
});

test('nobody chose yet: words on the main screen; another projector takes the empty place', () => {
  assert.deepEqual(assign([B, A], {}, 1), { prompter: A, wall: B });
  assert.deepEqual(assign([B], {}, 2), { prompter: B, wall: null });
  const other = { id: 9, label: 'Club', width: 1024, height: 768 };
  assert.deepEqual(assign([other, A], { prompter: A, wall: B }, 9), { prompter: A, wall: other });
});

// ── level ────────────────────────────────────────────────────────────────
const tone = (db, seconds = 5, rate = 48000) => Float32Array.from({ length: rate * seconds }, (_, n) => 10 ** (db / 20) * Math.sin((2 * Math.PI * 997 * n) / rate));
test('the loudness is the one of the standard: a full 997 Hz tone in both sides reads 0, in one -3.01', () => {
  assert.ok(Math.abs(measure([tone(0)], 48000).lufs + 3.01) < 0.05);
  assert.ok(Math.abs(measure([tone(-20), tone(-20)], 48000).lufs + 20) < 0.05);
  assert.ok(Math.abs(measure([tone(-20, 5, 44100), tone(-20, 5, 44100)], 44100).lufs + 20) < 0.05);
  assert.equal(measure([new Float32Array(48000)], 48000).lufs, -Infinity);
});

test('songs end up equally loud and none clips', () => {
  const songs = [{ lufs: -9, peak: 1 }, { lufs: -20, peak: 0.5 }, null];
  const g = gains(songs);
  assert.ok(Math.abs((songs[0].lufs + g[0]) - (songs[1].lufs + g[1])) < 1e-9);
  songs.forEach((s, i) => s && assert.ok(20 * Math.log10(s.peak) + g[i] <= -1 + 1e-9));
  assert.equal(g[2], 0);
  const one = gains([{ lufs: -9, peak: 0.9 }, { lufs: -40, peak: 1 }]);
  assert.ok(-9 + one[0] >= -20 - 1e-9, 'one odd song does not make the whole show silent');
});

// ── time ─────────────────────────────────────────────────────────────────
test('a screen stays within a few ms of the sound through late messages, and goes on without them', () => {
  const f = follower(); let worst = 0;
  for (let i = 0; i < 100; i += 1) {
    const late = i % 7 === 3 ? 60 : 2;
    f.hear(i * 0.1, 5000 + i * 100 + late);
    if (i > 5) worst = Math.max(worst, Math.abs(f.at(5000 + i * 100 + late) - (i * 0.1 + late / 1000)));
  }
  assert.ok(worst < 0.008, `${worst}`);
  assert.ok(Math.abs(f.at(5000 + 9900 + 8000) - 17.9) < 0.01, 'eight seconds without a word');
  f.hear(0, 20_000); assert.ok(Math.abs(f.at(20_000)) < 1e-9, 'the next song starts from nought at once');
  f.hear(3, 30_000, false); assert.equal(f.at(99_999), 3);
});

const SONG = { bar_seconds: 2, sections: [{ name: 'intro', at: 4 }, { name: 'verse', at: 12 }], length: 20, beats: Array.from({ length: 32 }, (_, i) => [4 + i / 2, 1 + (i >> 2), 1 + (i % 4)]), pedal: [{ at: 0, bank: 0, program: 1 }, { at: 12, bank: 1, program: 4 }] };
test('bars left, the beat, and the sound of the pedal at any place', () => {
  assert.deepEqual([whereIs(SONG, 4).section, whereIs(SONG, 4).next, whereIs(SONG, 4).bars], ['intro', 'verse', 4]);
  assert.equal(whereIs(SONG, 11.9).bars, 1); assert.equal(whereIs(SONG, 12).bars, 4);
  assert.deepEqual([whereIs(SONG, 5.1).beat, whereIs(SONG, 5.1).beats], [3, 4]);
  assert.equal(whereIs(SONG, 1).beat, 0);
  assert.equal(soundAt(SONG, 11).program, 1); assert.equal(soundAt(SONG, 13).program, 4);
  assert.equal(soundAt({ pedal: [] }, 3), null);
});

// The bytes are gx100's contract/gx100.json: copy them again if that file changes.
const hex = (b) => b.map((x) => x.toString(16).padStart(2, '0')).join(' ');
test('a memory is selected by SysEx, exactly as the contract says', () => {
  for (const [name, bytes] of [['U01-1', 'f0 41 10 00 00 00 00 0b 12 00 00 00 00 00 00 00 00 00 f7'], ['U02-2', 'f0 41 10 00 00 00 00 0b 12 00 00 00 00 00 00 00 05 7b f7'],
    ['U32-4', 'f0 41 10 00 00 00 00 0b 12 00 00 00 00 00 00 07 0f 6a f7'], ['U33-1', 'f0 41 10 00 00 00 00 0b 12 00 00 00 00 00 00 08 00 78 f7'],
    ['U50-4', 'f0 41 10 00 00 00 00 0b 12 00 00 00 00 00 00 0c 07 6d f7'], ['P01-1', 'f0 41 10 00 00 00 00 0b 12 00 00 00 00 00 00 0c 08 6c f7']]) assert.equal(hex(select(number(name))), bytes, name);
  assert.equal(WHERE[2], 0x10); assert.equal(where(select(199)), 199);
});
test('a change is asked back, sent once more, and then said to have failed', async () => {
  const run = async (answers, more = {}) => { const sent = []; const got = await change(5, { send: (b) => sent.push(b), ask: async () => answers.shift() ?? null, wait: async () => {}, ...more }); return [got, sent.length]; };
  assert.deepEqual(await run([5]), ['ok', 1]);
  assert.deepEqual(await run([4, 5]), ['ok', 2]);
  assert.deepEqual(await run([4, 4]), ['wrong', 2]);
  assert.deepEqual(await run([null]), ['unheard', 1]);
  assert.deepEqual(await run([4], { current: () => false }), [null, 1]);     // a newer change took over
});
