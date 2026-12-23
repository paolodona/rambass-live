import test from 'node:test';
import assert from 'node:assert/strict';
import { installDom } from './dom-stub.mjs';
import { pitchOf, setPitch, onPitch, shiftFor, pitchSay, pitchLine, pitchSwitch } from '../lib/pitch.js';
import { drafts } from '../lib/drafts.js';
import { audioPlayer } from '../lib/player.js';
import { soundAddress } from '../editors/arrangement-audio.js';
import { sound } from '../editors/lyrics-sound.js';
import { DrumPlayer } from '../editors/drums-player.js';

const tick = () => new Promise((r) => setTimeout(r, 0));
/** Every preview is ready at once; what was asked for is kept. */
function serve() {
  const asked = [];
  globalThis.fetch = async (url) => { asked.push(url); return { status: 206, ok: true, body: null, headers: { get: () => null } }; };
  return asked;
}

test('one pitch per song, the gig one unless somebody chose, kept with the drafts', () => {
  assert.equal(pitchOf('p/one'), 'gig');
  setPitch('p/one', 'original');
  assert.equal(pitchOf('p/one'), 'original');
  assert.equal(drafts.get('p/one.pitch'), 'original');
  assert.equal(pitchOf('p/two'), 'gig');
  assert.equal(shiftFor('p/one', { shift: -1 }), 0);
  assert.equal(shiftFor('p/two', { shift: -1 }), -1);
  assert.equal(shiftFor('p/two', {}), 0);           // the drums: the server gave them no shift
  setPitch('p/one', 'gig');
  assert.equal(shiftFor('p/one', { shift: -1 }), -1);
});

test('everybody listening to the song hears a change, and only of that song', () => {
  const heard = []; let here = true;
  onPitch('w/a', (p) => heard.push(['a', p]));
  onPitch('w/b', (p) => heard.push(['b', p]));
  onPitch('w/a', (p) => heard.push(['gone', p]), () => here);
  setPitch('w/a', 'original');
  setPitch('w/a', 'original');                       // no change, nothing said
  here = false;
  setPitch('w/a', 'gig');
  here = true;
  setPitch('w/a', 'original');                       // a player that left stays forgotten
  assert.deepEqual(heard, [['a', 'original'], ['gone', 'original'], ['a', 'gig'], ['a', 'original']]);
});

test('the switch says what it does, or nothing when there is nothing to switch', () => {
  installDom();
  assert.equal(pitchSay({ shift: -1 }), 'The recording is half a step higher than the gig.');
  assert.equal(pitchSay({ shift: 2 }), 'The recording is 1 step lower than the gig.');
  assert.match(pitchSay({ pitch_unknown: true }), /Nobody has said in Song facts/);
  assert.match(pitchSay({ pitch_unknown: true }), /key or tuning/);   // either answers it
  assert.equal(pitchSay({}), '');
  assert.equal(pitchSwitch({ ref: 's/none', pitch: {} }), null);
  const unknown = pitchSwitch({ ref: 's/unknown', pitch: { pitch_unknown: true } });
  assert.equal(unknown.querySelectorAll('button').length, 0);
  assert.match(unknown.textContent, /plays at its own pitch/);
  const el = pitchSwitch({ ref: 's/x', pitch: { shift: -1 } });
  const [gig, original] = el.querySelectorAll('button');
  assert.deepEqual([gig.textContent, original.textContent], ['Gig pitch', 'Original pitch']);
  assert.equal(gig.getAttribute('aria-pressed'), 'true');
  original.listeners.click[0]();
  assert.equal(pitchOf('s/x'), 'original');
  assert.equal(original.getAttribute('aria-pressed'), 'true');
  assert.equal(gig.getAttribute('aria-pressed'), 'false');
});

test('a key of the recording that does not fit is said beside the switch', () => {
  installDom();
  const problem = 'The key of the recording (D#) is major and the key of the song (Em) is minor.';
  const el = pitchSwitch({ ref: 's/odd', pitch: { shift: -1, problem } });
  assert.equal(el.querySelectorAll('button').length, 2);           // the tunings still answer
  assert.match(el.textContent, /is major and the key of the song/);
  const alone = pitchSwitch({ ref: 's/odd2', pitch: { problem } });  // and with nothing to switch
  assert.match(alone.textContent, /is major and the key of the song/);
});

test('a player has no switch of its own and says what the song switch did', () => {
  installDom();
  const output = { path: 'source/x.wav', label: 'Original recording', shift: -1 };
  assert.equal(pitchLine('l/a', output), 'Shifted half a step down to match the gig.');
  const { el } = audioPlayer('l/a', output);
  assert.ok(!el.querySelectorAll('button').some((b) => /pitch/.test(b.textContent)));
  setPitch('l/a', 'original');
  assert.match(el.textContent, /Original pitch, not the one of the gig\./);
  assert.equal(pitchLine('l/a', { path: 'stems/drums.wav' }), '');
});

test('a player plays the pitch of the song, and a flick carries on from the same place', async () => {
  installDom();
  const asked = serve();
  const player = audioPlayer('a/p', { path: 'source/x.wav', label: 'Original recording', shift: -1, sha256: 'abc' });
  const { media } = player;
  media.paused = true;
  media.play = async () => { media.paused = false; };
  media.pause = () => { media.paused = true; };
  media.readyState = 1;
  await player.seek(30);
  assert.match(media.src, /shift=-1/);
  assert.equal(media.currentTime, 30);
  assert.equal(media.paused, false);
  media.currentTime = 42;
  setPitch('a/p', 'original');
  for (let i = 0; i < 5; i += 1) await tick();
  assert.doesNotMatch(media.src, /shift/);
  assert.equal(media.currentTime, 42);
  assert.equal(media.paused, false);
  assert.ok(asked.length >= 2);
});

test('the by-ear tools and the lyrics ask for the pitch of the song', async () => {
  installDom();
  const output = { path: 'source/x.wav', sha256: 'abc', shift: -1 };
  assert.match(soundAddress('e/a', output).url, /shift=-1/);
  setPitch('e/a', 'original');
  assert.doesNotMatch(soundAddress('e/a', output).url, /shift/);
  const original = soundAddress('e/a', output).key;
  setPitch('e/a', 'gig');
  assert.notEqual(soundAddress('e/a', output).key, original);    // another copy, not the one kept

  serve();
  const snd = sound('y/a');
  const { media } = snd;
  media.addEventListener = (name, fn) => { if (name === 'loadedmetadata') setTimeout(fn, 0); };
  snd.choose(output, [[0, 0]]);
  assert.ok(await snd.load());
  assert.match(media.src, /shift=-1/);
  setPitch('y/a', 'original');
  assert.ok(await snd.load());
  assert.doesNotMatch(media.src, /shift/);
});

test('the drum page asks for the band at the pitch of the song; which side moves is the server\'s', () => {
  const p = new DrumPlayer('d/a', { hits: () => [], clicks: () => [], shift: -1 });
  const s = { bar: 5, beat: 3, clips: { ref: 'r', 'ref-band': 'b' } };
  assert.match(p.url(s, 'ref-band'), /&shift=-1/);
  assert.match(p.url(s, 'ref'), /&shift=-1/);
  setPitch('d/a', 'original');
  assert.doesNotMatch(p.url(s, 'ref-band'), /shift/);
  p.close();
});
