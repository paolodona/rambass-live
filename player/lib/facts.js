// What the prerequisites check found out about the sound, the pedal and the machine, in words. Pure.
// Every line: {id, title, level, text}. level: 'ok', 'look' (somebody should know), 'stop'.

const line = (id, title, level, text = '') => ({ id, title, level, text });

/** `t`: what the engine tried out (ui/engine.js, `prerequisites`). */
export function tried(t, settings = {}) {
  if (!t) return [line('sound', 'The sound', 'stop', 'The sound did not answer. Close the player, open it again and repeat the check.')];
  const out = [];
  if (!settings.sound) out.push(line('card', 'The sound card', 'stop', 'Nobody has chosen one yet.'));
  else if (!t.card) out.push(line('card', 'The sound card', 'stop', `${settings.sound.label} is not connected.`));
  else {
    out.push(line('card', 'The sound card', 'ok', `${t.card}, ${t.channels >= 2 ? 'stereo' : 'one channel only'}, ${Math.round(t.latency * 1000)} ms behind.`));
    if (t.channels < 2) out[out.length - 1].level = 'stop';
    if (t.usual === t.card) out.push(line('usual', 'Windows uses the same sound card', 'look', 'Its own sounds would go to the PA. Choose another one for Windows, in its sound settings.'));
  }
  if (t.gaps === null) out.push(line('gaps', 'Gaps in the sound', 'look', 'They could not be counted.'));
  else out.push(t.gaps ? line('gaps', `${t.gaps} ${t.gaps === 1 ? 'gap' : 'gaps'} in the sound`, 'stop', `In ${t.seconds} seconds, ${Math.round(t.lost * 1000)} ms were lost. Look at the programs and drivers below, change the USB port, and check again.`)
    : line('gaps', 'No gap in the sound', 'ok', `${t.seconds} seconds, while the player loaded songs and filled and emptied its memory at the same time.`));
  if (t.stood) out.push(line('stood', 'The sound card stood still', 'stop', 'Its clock stopped during the test. Change the USB cable or the port.'));
  if (t.wants) {
    const { pedal } = t;
    if (!settings.pedalOut) out.push(line('pedal', 'The pedal', 'stop', 'The show changes its sounds, and nobody has chosen the pedal yet.'));
    else if (!pedal.there) out.push(line('pedal', 'The pedal', 'stop', `${settings.pedalOut} is not connected, or switched off.`));
    else {
      out.push(pedal.who ? line('pedal', 'The GX-100 answers', 'ok', settings.pedalOut) : line('pedal', 'The pedal did not say who it is', 'look', `${settings.pedalOut} is connected, but gave no answer over USB.`));
      const wrong = pedal.changes.filter((c) => c.got !== null && c.got !== c.want); const mute = pedal.changes.some((c) => c.got === null); const list = pedal.changes.map((c) => c.want).join(', ');
      if (wrong.length) out.push(line('changes', 'The pedal goes to other memories', 'stop', `${wrong.map((c) => `Sent ${c.want}, and it went to ${c.got}`).join('. ')}. Look at MIDI RX CHANNEL and at the PROGRAM MAP in the pedal.`));
      else if (mute) out.push(line('changes', 'Patch changes were sent', 'look', `The pedal did not say where it went. Look at it: it went through ${list}, and shows ${pedal.last} now.`));
      else out.push(line('changes', 'The patch changes arrive', 'ok', `It went to ${list}, and said so.`));
    }
  }
  if (!settings.foot) out.push(line('foot', 'The footswitch', 'look', 'None is learned yet: only the keyboard starts the songs.'));
  else if (!t.input) out.push(line('foot', 'The footswitch', 'stop', `${settings.pedalIn} is not connected.`));
  else out.push(t.taps ? line('foot', 'The footswitch works', 'ok', 'It was pressed since the player was opened.') : line('foot', 'Press the footswitch once', 'look', 'Nobody has pressed it since the player was opened. Then check again.'));
  return out;
}

const names = (list) => `${list.slice(0, 5).map((x) => `${x.song}: ${x.path || x.file}`).join('. ')}${list.length > 5 ? `. And ${list.length - 5} more` : ''}`;
const many = (n) => `${n} ${n === 1 ? 'file' : 'files'}`;
/** The files. `f`: {count, damaged} of the show on this computer, and its Drive folder: `drive` is
 *  undefined for a show from before the site told, null when the site has no Drive; `folder`, `list`
 *  (lib/drive.js, `compare`), and `before`, the last day everything there was right. */
export function filed(f) {
  if (!f) return [];
  const out = [f.damaged.length ? line('files', 'Files of the show are damaged', 'stop', `${f.damaged.slice(0, 5).join(' ')} Open the show file again.`)
    : line('files', `The show is whole: ${many(f.count)}`, 'ok', 'On this computer, checked one by one. The player plays these and needs no Drive during the gig.')];
  if (f.drive === null) return [...out, line('drive', 'Google Drive is not compared', 'look', 'The site was not connected to Drive when this show was downloaded.')];
  if (!f.drive) return [...out, line('drive', 'Google Drive is not compared', 'look', 'This show is from before the site wrote down where its files are in Drive. Download it again.')];
  if (!f.folder) {
    return [...out, f.before ? line('drive', 'Google Drive is closed', 'ok', `Its folder was complete for this show on ${f.before}.`)
      : line('drive', 'The Google Drive folder is not here', 'stop', 'Start Google Drive on this computer and sign in, or choose the folder "Rambass Live" with the button above.')];
  }
  const of = (state) => f.list.filter((x) => x.state === state); const bad = (state, title, text) => { const l = of(state); if (l.length) out.push(line(`drive-${state}`, title(l), 'stop', `${text} ${state === 'moved' ? l.slice(0, 5).map((x) => `${x.song}: ${x.found}, and belongs in ${x.path}`).join('. ') : names(l)}.`)); };
  if (f.list.every((x) => x.state === 'ok')) out.push(line('drive', `Google Drive is complete: ${many(f.list.length)}`, 'ok', `All in the right folder, and the same as in the show. ${f.folder}`));
  bad('missing', (l) => `${many(l.length)} not in the Drive folder`, 'Let Google Drive finish, or look whether somebody deleted or renamed it.');
  bad('moved', (l) => `${many(l.length)} in the wrong folder`, 'Move it back in Drive.');
  bad('cloud', (l) => `${many(l.length)} still only in the cloud`, 'In Google Drive, choose "Available offline" for Rambass Live, or "Mirror files" in its settings, with internet.');
  bad('other', (l) => `${many(l.length)} not the same as in the show`, 'Either Google Drive has not finished, or it was changed after this show was downloaded. Let Drive finish; if it stays, download the show again.');
  bad('unsent', (l) => `${many(l.length)} not in Google Drive when the show was downloaded`, 'Look at the Drive page of the site, then download the show again.');
  return out;
}

/** `f`: the facts of windows/processes.ps1. What Windows does not tell is null, and not a fault. */
export function machine(f, { keepNetwork = false } = {}) {
  if (!f) return [];
  const out = []; const say = (bad, id, good, title, text, level = 'look') => out.push(bad ? line(id, title, level, text) : line(id, good, 'ok'));
  if (f.wireless.length || f.airplane !== null) say(f.wireless.length && !f.airplane && !keepNetwork, 'airplane', f.wireless.length && keepNetwork ? 'Wireless is on, as you wanted' : 'Airplane mode, or as good as', 'Wireless is on', `${f.wireless.join(', ')}. Switch airplane mode on, or press "Get it ready for the gig".`, 'stop');
  if (f.bluetoothInput) out.push(line('btinput', 'A Bluetooth keyboard or mouse is in use', 'look', 'It would be lost in airplane mode. Take one with a cable or with its own USB stick.'));
  say(f.freeMemory < 2000, 'memory', `Enough memory: ${(f.freeMemory / 1000).toFixed(1)} GB free`, 'Little memory is free', `${(f.freeMemory / 1000).toFixed(1)} GB. Close programs, or restart.`, f.freeMemory < 1000 ? 'stop' : 'look');
  say(f.paging > 200 && f.freeMemory < 2000, 'paging', 'Memory is not swapped to the disk', 'Memory is being swapped to the disk', `${Math.round(f.paging)} pages a second. That is a computer short of memory, or a program just starting. Check again in a few minutes.`, 'stop');
  if (f.pageFile === false) out.push(line('pagefile', 'The page file is switched off', 'look', 'Let Windows manage it: without one, a full memory ends programs, this one too.'));
  say(f.diskBusy > 30, 'disk', 'The disk is quiet', 'The disk is busy', `${Math.round(f.diskBusy)} % of the time.`, 'stop');
  if (f.badDisks.length) out.push(line('health', 'A disk is failing', 'stop', `${f.badDisks.join(', ')}. Copy what is on it and replace it.`));
  if (f.spinning) out.push(line('ssd', 'The show is on a disk that turns', 'look', 'Vibration on a stage can stop it. An SSD is safer.'));
  if (f.throttled) say(f.throttled < 95, 'heat', 'The processor is not held back', 'The processor is held back', `It may only use ${Math.round(f.throttled)} % of its speed: too hot, or saving power. Give it air.`, 'stop');
  if (f.fastStart !== null) say(f.fastStart, 'faststart', 'Shutting down really shuts down', 'Fast start is on', 'After "Shut down" Windows then goes on with its old state. "Get it ready for the gig" switches it off.');
  say(f.days > 2, 'restart2', 'Restarted lately', `Not restarted for ${Math.floor(f.days)} days`, 'Restart it on the day of the gig.');
  if (f.usbSleep !== null) say(f.usbSleep > 0, 'usb', 'USB ports stay awake', `${f.usbSleep} USB ports may go to sleep`, '"Get it ready for the gig" keeps them awake.');
  // The Scarlett Solo takes its power from the USB port, and a hub without its own supply is too weak.
  if (f.onHub) out.push(line('hub', 'The sound card is on a USB hub', 'look', 'A Scarlett takes its power from the USB port. Plug it straight into the computer.'));
  if (f.badDevices.length) out.push(line('devices', 'Windows has trouble with a device', 'look', `${f.badDevices.slice(0, 5).join(', ')}. Put its driver right, or switch it off in the Device Manager.`));
  if (f.background) out.push(line('scheduling', 'Windows puts background programs first', 'look', 'System, Advanced, Performance: choose "Programs".'));
  if (f.startup.length) out.push(line('startup', `${f.startup.length} ${f.startup.length === 1 ? 'program starts' : 'programs start'} with Windows`, 'look', `${f.startup.slice(0, 8).join(', ')}. They come back at every restart. Switch off what the gig does not need: Task Manager, Startup apps.`));
  return out;
}
