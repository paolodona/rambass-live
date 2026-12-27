// What still stands between this computer and the gig, in plain words. Pure.
// level 'stop': the show would go wrong.  'look': somebody should know.

const GB = 1e9;
export function ready({ show, damaged = [], engine = {}, screens, settings, checks, programs, facts, computer, windows = true }) {
  const out = []; const say = (level, where, text) => out.push({ level, where, text });
  if (!show) { say('stop', 'show', 'Open a show first.'); return out; }
  for (const d of damaged) say('stop', 'show', d);
  for (const p of show.problems || []) say('look', 'show', p);
  for (const s of show.songs) for (const p of s.problems || []) say('look', 'songs', `${s.title}: ${p}`);
  if (engine.measuring) say('look', 'songs', `Listening to song ${engine.measuring[0]} of ${engine.measuring[1]} to set its volume.`);
  if (!settings.sound) say('stop', 'sound', 'Choose the sound card.');
  else if (!engine.card) say('stop', 'sound', `${settings.sound.label} is not connected.`);
  else if (engine.usual && engine.usual === engine.card) say('look', 'sound', 'Windows uses this sound card for its own sounds too. Choose another one in the sound settings of Windows, so no ding ever goes to the PA.');
  if (!screens?.now?.prompter) say('stop', 'screens', 'There is no screen for the teleprompter.');
  if (!screens?.now?.wall) say('look', 'screens', 'There is no screen for the LED wall.');
  if (show.songs.some((s) => s.pedal?.length)) {
    if (!settings.pedalOut) say('look', 'pedal', 'Choose the pedal, or its sounds will not change.');
    else if (engine.outs && !engine.outs.includes(settings.pedalOut)) say('stop', 'pedal', `${settings.pedalOut} is not connected.`);
  }
  if (!settings.foot) say('look', 'pedal', 'No footswitch yet: only the keyboard starts the songs.');
  else if (engine.ins && !engine.ins.includes(settings.pedalIn)) say('stop', 'pedal', `The footswitch (${settings.pedalIn}) is not connected.`);
  if (computer?.battery) say('stop', 'computer', 'This computer runs on its battery. Plug it in.');
  if (computer?.low) say('look', 'computer', `The disk is nearly full: ${(computer.disk / GB).toFixed(1)} GB left.`);
  // What was said above already is not said twice.
  for (const f of facts || []) if (f.level !== 'ok' && !['card', 'usual', 'foot', 'files'].includes(f.id)) say(f.level, 'facts', `${f.title}. ${f.text}`);
  if (windows) {
    // Nothing about Windows until somebody runs the check: at home, trying things out, it is not needed.
    if (checks) for (const c of checks) if (!c.ok && !(c.id === 'network' && settings.keepNetwork)) say(['sleep', 'updates', 'restart', 'notifications'].includes(c.id) ? 'stop' : 'look', 'computer', `${c.title}: not yet${c.detail ? ` (${c.detail})` : ''}.`);
    for (const p of programs || []) if (p.level !== 'fine') say(p.level, 'programs', `${p.title}: ${p.why}`);
  }
  return out;
}
