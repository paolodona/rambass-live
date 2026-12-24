// The song facts form, without the form: what to show, what is wrong, what to send. Pure.
export const FIELDS = ['bpm', 'time_signature', 'bars', 'count_in_bars', 'key', 'tuning', 'recording_key', 'recording_tuning', 'drum_placement', 'notes'];

/** How the drums go on the click (`drums.placement`): by the beats found in the recording (the
 *  default) -- the map the original is stretched by, so the new part and the stretched original
 *  cannot disagree about where the beats are -- or, for a part reviewed on it, the
 *  transcription's own reading of the beat. */
export const PLACEMENTS = [['', 'By the beats found in the recording'], ['own', 'By the transcription\'s own reading of the beat']];

/** Semitones from standard, as the dropdown offers them. */
export const TUNINGS = [['0', 'Standard'], ['-1', 'Half a step down'], ['-2', '1 step down'],
  ['-3', '1½ steps down'], ['-4', '2 steps down']];

export function tuningName(tuning) {
  const n = Number(tuning) || 0;
  const known = TUNINGS.find(([v]) => Number(v) === n);
  return known ? known[1] : `${Math.abs(n)} semitones ${n < 0 ? 'down' : 'up'}`;
}

const NOTES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
const LETTERS = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

const KEY = /^\s*([A-G])([#♯b♭]?)(\s*(?:m|min|maj|minor|major)?)\s*$/;
/** Is this a key, as the server reads one (`pitch.parse_key`)? Sharps and flats both. */
export const isKey = (text) => KEY.test(String(text || '').replace(/^\s*([a-g])/, (c) => c.toUpperCase()));

/** The key the audience hears, or '' when it is the written one or the text is not a key. */
export function sounds(key, tuning) {
  const found = KEY.exec(key || '');
  const n = Number(tuning) || 0;
  if (!found || !n) return '';
  const [, letter, accidental, mode] = found;
  const shift = { '#': 1, '♯': 1, b: -1, '♭': -1 }[accidental] || 0;
  return NOTES[(((LETTERS[letter] + shift + n) % 12) + 12) % 12] + mode;
}

/** 'key Em, tuned 1 step down (sounds Dm), the album sounds Ebm'. */
export function keyLine({ key, tuning, recording_key: album } = {}) {
  const heard = sounds(key, tuning);
  const tuned = Number(tuning) ? `tuned ${tuningName(tuning).toLowerCase()}${heard ? ` (sounds ${heard})` : ''}` : '';
  return [key && `key ${key}`, tuned, album && `the album sounds ${album}`].filter(Boolean).join(', ');
}

export function toForm(facts = {}) {
  const text = (v) => (v === null || v === undefined ? '' : String(v));
  return {
    bpm: Number(facts.bpm) > 0 ? text(facts.bpm) : '',
    time_signature: text(facts.time_signature),
    bars: Number(facts.bars) > 0 ? text(facts.bars) : '',       // 0 means nobody has counted yet
    count_in_bars: text(facts.count_in_bars),
    key: text(facts.key),
    tuning: text(Number(facts.tuning) || 0),
    recording_key: text(facts.recording_key),           // '' is "nobody has said"
    recording_tuning: text(facts.recording_tuning),     // '' is unknown, '0' is standard
    drum_placement: text(facts.drum_placement),         // '' is the transcription's own reading
    notes: text(facts.notes),
  };
}

const NUM = (s) => Number(String(s).trim().replace(',', '.'));    // 116,03 is how it is typed here

export function check(form) {
  const bad = {};
  if (form.bpm.trim() === '' || !(NUM(form.bpm) > 20 && NUM(form.bpm) <= 300)) {
    bad.bpm = 'Type a tempo between 21 and 300, for example 116.03.';
  }
  if (!/^\s*\d{1,2}\s*\/\s*(1|2|4|8|16)\s*$/.test(form.time_signature) || /^\s*0+\s*\//.test(form.time_signature)) {
    bad.time_signature = 'Type it like 4/4 or 6/8.';
  }
  if (form.bars.trim() !== '' && (!/^\d{1,4}$/.test(form.bars.trim()) || Number(form.bars) > 2000)) bad.bars = 'Type a whole number of bars.';
  if (!/^\d{1,2}$/.test(form.count_in_bars.trim()) || Number(form.count_in_bars) > 16) bad.count_in_bars = 'Type a whole number up to 16, or 0 for no count-in.';
  if (form.recording_key && form.recording_key.trim() && !isKey(form.recording_key)) bad.recording_key = 'Write it like C#m or Eb, or leave it empty.';
  return bad;
}

/** Only what the person changed, in the types the server wants. */
export function changes(form, facts) {
  const was = toForm(facts);
  const out = {};
  for (const name of FIELDS) {
    const now = name === 'notes' ? form[name] : form[name].trim();
    if (now === was[name]) continue;
    if (name === 'bpm') out.bpm = NUM(now);
    else if (name === 'bars') out.bars = now === '' ? 0 : Number(now);
    else if (name === 'tuning') out.tuning = Number(now);
    else if (name === 'recording_tuning') out.recording_tuning = now === '' ? 'unknown' : Number(now);
    else if (name === 'count_in_bars') out.count_in_bars = Number(now);
    else if (name === 'time_signature') out.time_signature = now.replace(/\s/g, '');
    else out[name] = now;
  }
  return out;
}
