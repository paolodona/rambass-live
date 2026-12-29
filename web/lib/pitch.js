// One pitch per song: the gig's, or the recording's own. Every player of the song asks here, so
// flicking the switch at the top of the page moves all of them, and the choice outlives a reload.
//
// The browser only says which. What moves, and how far, is the server's (`hosted/pitch.py`): an
// output carries the `shift` that brings it to the gig, and has none when it never moves, like
// the drums.
import { drafts } from './drafts.js';
import { h } from './dom.js';

export const GIG = 'gig';
export const ORIGINAL = 'original';
const key = (ref) => `${ref}.pitch`;
const watchers = new Set();

/** 'gig' unless somebody chose 'original' for this song. */
export function pitchOf(ref) { return drafts.get(key(ref)) === ORIGINAL ? ORIGINAL : GIG; }

export function setPitch(ref, value) {
  const next = value === ORIGINAL ? ORIGINAL : GIG;
  if (next === pitchOf(ref)) return;
  drafts.set(key(ref), next);
  for (const w of [...watchers]) {
    if (w.ref !== ref) continue;
    // A player that left the page forgets; it asks again at its next Play.
    if (!w.alive()) { watchers.delete(w); continue; }
    try { w.fn(next); } catch (err) { console.error(err); }
  }
}

/** `fn(pitch)` on every change of this song's pitch while `alive()`. Returns a way to stop. */
export function onPitch(ref, fn, alive = () => true) {
  const w = { ref, fn, alive };
  watchers.add(w);
  return () => watchers.delete(w);
}

/** The semitones to ask the server for: `output.shift` at the gig pitch, 0 at the original. */
export function shiftFor(ref, output) { return pitchOf(ref) === GIG ? Number(output?.shift) || 0 : 0; }

/** What the switch says, or '' when there is nothing to switch. `pitch` is the song page's. */
export function pitchSay(pitch = {}) {
  if (pitch.pitch_unknown) return 'Nobody has said in Song facts what key or tuning the album recording is in, so it plays at its own pitch.';
  const shift = Number(pitch.shift) || 0;
  if (!shift) return '';
  const steps = Math.abs(shift) / 2;
  const much = steps === 0.5 ? 'half a step' : `${steps} step${steps > 1 ? 's' : ''}`;
  return `The recording is ${much} ${shift < 0 ? 'higher' : 'lower'} than the gig.`;
}

/** What has been done to what is playing now, for the line under a player, or ''. */
export function pitchLine(ref, output = {}) {
  if (output.pitch_unknown) return 'Original pitch: nobody has said in Song facts what key or tuning this recording is in.';
  if (!output.shift) return '';
  if (pitchOf(ref) === ORIGINAL) return 'Original pitch, not the one of the gig.';
  const steps = Math.abs(output.shift) / 2;
  const much = steps === 0.5 ? 'half a step' : `${steps} step${steps > 1 ? 's' : ''}`;
  return `Shifted ${much} ${output.shift < 0 ? 'down' : 'up'} to match the gig.`;
}

/** The switch for the top of the song: two buttons and what they mean, a sentence when nobody
 *  knows the pitch of the recording, null when there is nothing to switch. `song` is the page. */
export function pitchSwitch(song) {
  const pitch = song.pitch || {};
  const say = pitchSay(pitch);
  // A key of the recording that does not fit (written by hand): the tunings answer, and it is said.
  const problem = pitch.problem ? h('span', { class: 'pitch-problem' }, ` ${pitch.problem}`) : null;
  if (!say) return problem && h('p', { class: 'pitch quiet' }, problem);
  if (!pitch.shift) return h('p', { class: 'pitch quiet' }, say, problem);
  const pick = (value, label) => h('button', { type: 'button', class: 'btn small', 'data-focus': `pitch-${value}`,
    'aria-pressed': String(pitchOf(song.ref) === value), onclick: () => setPitch(song.ref, value) }, label, h('span', { class: 'pitch-word' }, ' pitch'));
  const buttons = [pick(GIG, 'Gig'), pick(ORIGINAL, 'Original')];
  const el = h('div', { class: 'pitch', role: 'group', 'aria-label': 'Pitch of the recording' }, h('div', { class: 'seg' }, buttons),
    // Read out, not shown: the line under the player already says what was moved.
    h('span', { class: 'sr' }, ` ${say}`), problem);
  const paint = () => { buttons[0].setAttribute('aria-pressed', String(pitchOf(song.ref) === GIG)); buttons[1].setAttribute('aria-pressed', String(pitchOf(song.ref) === ORIGINAL)); };
  onPitch(song.ref, paint, () => el.isConnected);
  return el;
}
