// The song facts form, without the form: what to show, what is wrong, what to send. Pure.
export const FIELDS = ['bpm', 'time_signature', 'bars', 'count_in_bars', 'key', 'notes'];

export function toForm(facts = {}) {
  const text = (v) => (v === null || v === undefined ? '' : String(v));
  return {
    bpm: Number(facts.bpm) > 0 ? text(facts.bpm) : '',
    time_signature: text(facts.time_signature),
    bars: Number(facts.bars) > 0 ? text(facts.bars) : '',       // 0 means nobody has counted yet
    count_in_bars: text(facts.count_in_bars),
    key: text(facts.key),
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
    else if (name === 'count_in_bars') out.count_in_bars = Number(now);
    else if (name === 'time_signature') out.time_signature = now.replace(/\s/g, '');
    else out[name] = now;
  }
  return out;
}
