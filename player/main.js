// Ramba Player. This process holds the show together: it decides what happens next, keeps the
// windows on their screens and brings back whatever falls over. It is never in the way of the
// sound: the engine window gets a whole song and plays it by itself (docs/gig-player.md).
import { app, BrowserWindow, dialog, ipcMain, net, powerMonitor, powerSaveBlocker, protocol, screen, session, shell } from 'electron';
import { execFile, spawn } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, rmSync, statSync, renameSync, writeFileSync } from 'node:fs';
import { copyFile, rm, statfs } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import * as machine from './lib/machine.js';
import * as library from './lib/library.js';
import { assign, describe } from './lib/screens.js';
import { read, write } from './lib/state.js';
import { close, gigmode, processes } from './lib/gigmode.js';
import { judge } from './lib/processes.js';
import { filed, machine as machineFacts, tried } from './lib/facts.js';
import * as drive from './lib/drive.js';
import { follow as followDrive } from './lib/follow.js';
import * as newPlayer from './lib/update.js';

const HERE = import.meta.dirname;
const shared = app.isPackaged ? path.join(process.resourcesPath, 'shared') : path.join(HERE, '..', 'web');
const script = app.isPackaged ? path.join(process.resourcesPath, 'windows', 'gigmode.ps1') : path.join(HERE, 'windows', 'gigmode.ps1');
if (process.env.RAMBA_PLAYER_DATA) app.setPath('userData', process.env.RAMBA_PLAYER_DATA);
const DATA = app.getPath('userData');
const SHOWS = path.join(DATA, 'shows'); const SETTINGS = path.join(DATA, 'settings.json');
const STATE = path.join(DATA, 'state.json'); const LOG = path.join(DATA, 'log.txt'); const CLOSED = path.join(DATA, 'closed');
const LOOK = path.join(path.dirname(script), 'processes.ps1');
const PROGRAM_DATA = path.join(process.env.ProgramData || DATA, 'Ramba Player');
const PAGES = ['control', 'engine', 'wall', 'prompter'];

// Chromium saves power in windows it thinks nobody looks at. Here every window counts.
for (const s of ['disable-renderer-backgrounding', 'disable-background-timer-throttling', 'disable-backgrounding-occluded-windows', 'disable-gpu-process-crash-limit']) app.commandLine.appendSwitch(s);
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
app.commandLine.appendSwitch('disable-features', 'CalculateNativeWinOcclusion,HardwareMediaKeyHandling,MediaSessionService,Translate');
protocol.registerSchemesAsPrivileged(['app', 'show'].map((scheme) => ({ scheme, privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true, corsEnabled: true } })));

let settings = { screens: {}, sound: null, pedalOut: '', pedalIn: '', foot: null, size: 2, wallDelay: 0, count: 0, trims: {}, show: null, autostart: false, holding: null, fine: [], keepNetwork: false, driveFolder: '', driveRight: {}, freeze: false, ...read(SETTINGS) };
let show = null; let state = machine.start([]); let onStage = false; let quitting = false; let awake = null;
let holding = false;        // the picture before the first song; a show picked up in the middle has none
let heard = { at: 0, running: false, index: -1 }; let engineSays = {}; let damaged = []; let measured = {};
const alarms = new Map(); const windows = {}; const born = {}; let checks = null; let found = null; let trial = null; let files = null; let busy = '';

export const log = (...what) => {
  const line = `${new Date().toISOString()} ${what.map((w) => (typeof w === 'string' ? w : JSON.stringify(w))).join(' ')}\n`;
  try {
    mkdirSync(DATA, { recursive: true });
    if (existsSync(LOG) && statSync(LOG).size > 5e6) renameSync(LOG, `${LOG}.old`);
    appendFileSync(LOG, line);
  } catch { /* the show matters more than its diary */ }
  if (process.env.RAMBA_PLAYER_SAY) process.stdout.write(line);
};
process.on('uncaughtException', (err) => log('ERROR', err.stack || String(err)));
process.on('unhandledRejection', (err) => log('ERROR', err?.stack || String(err)));

// ── the show ─────────────────────────────────────────────────────────────
const tell = (who, name, data) => { const w = windows[who]; if (w && !w.isDestroyed() && !w.webContents.isCrashed()) w.webContents.send('gig', name, data); };
const tellAll = (name, data) => PAGES.forEach((p) => tell(p, name, data));
const saveSettings = () => write(SETTINGS, settings);
const lengthOf = (song) => measured[song.ref]?.seconds;
const songs = () => (show?.songs || []).map((s) => ({ ...s, length: lengthOf(s), gain: (measured[s.ref]?.gain || 0) + (settings.trims[s.ref] || 0) }));
const view = () => ({ show: show && { ...show, songs: songs() }, state: { index: state.index, phase: state.phase, holding: holding && onStage }, onStage, alarms: [...alarms.values()], settings, update });
const publish = () => tellAll('view', view());

function saveState(sure = false) {
  try { write(STATE, { show: show?.id, index: state.index, phase: state.phase, at: heard.running ? heard.at : null, wall: Date.now(), onStage, holding }, { sure }); } catch (err) { log('state not saved', String(err)); }
}
function act(what, n, from = '') {
  const before = state; const done = machine.press(state, what, performance.now(), n);
  state = done.state;
  if (before === state) return false;
  holding = false;
  log(from || 'press', what, `${before.index + 1} ${before.phase} -> ${state.index + 1} ${state.phase}`);
  follow(done.act); return true;
}
/** Make the sound do what the show says. */
function follow(what, at = 0) {
  if (what === 'play') tell('engine', 'play', { index: state.index, at });
  if (what === 'stop') tell('engine', 'stop');
  if (what === 'select') { heard = { at: 0, running: false, index: state.index }; tell('engine', 'select', { index: state.index }); }
  saveState(); publish();
}
function songEnded() {
  const before = state; state = machine.ended(state, performance.now()).state;
  if (before === state) return;
  log('ended', show.songs[before.index].title, '->', state.phase, state.index + 1);
  if (state.phase !== 'playing') follow('select'); else { saveState(); publish(); }
  if (leaving && state.phase !== 'playing') offStage();
}
/** Something the band has to know, kept small on the teleprompter. null: it is over. */
function alarm(id, text) {
  if ((alarms.get(id) || null) === text) return;
  if (text) alarms.set(id, text); else alarms.delete(id);
  log('alarm', id, text || 'over'); publish();
}

async function useShow(next, { index = 0 } = {}) {
  show = next; files = null; settings.show = next?.id || null; saveSettings();
  measured = next ? read(path.join(SHOWS, next.id, 'levels.json')) : {};
  state = machine.start(show?.songs || [], index);
  damaged = next ? await library.verify(path.join(SHOWS, next.id), next) : [];
  if (damaged.length) log('damaged', damaged);
  tell('engine', 'show', { ...view(), index: state.index });
  publish();
}

// ── kept up to date ──────────────────────────────────────────────────────
/** What the folder Google Drive syncs says about the show in use; null before the first look. */
let newest = null; let update = null; let looking = false; let checking = false;
async function keepUp() {
  if (looking || checking || busy || onStage || settings.freeze || process.env.RAMBA_PLAYER_NO_FOLLOW) return;
  looking = true;
  try {
    const dir = await drive.find(settings.driveFolder, app.getPath('home'));
    const before = update?.state;
    if (!dir) { update = { state: 'nodrive' }; return; }
    const current = show;
    const got = await followDrive(dir, SHOWS, current, { damaged: damaged.length > 0, stop: () => onStage || show !== current, tell: (n, all) => tell('control', 'updating', [n, all]) });
    // Somebody may have started the show, or opened another, while the files were read.
    if (onStage || show !== current || got.state === 'stopped') return;
    update = { state: got.state, missing: got.missing, at: new Date().toISOString() };
    if (got.show) {
      log('show updated from Drive', got.show.name, got.show.id);
      await useShow(got.show, { index: state.index }); tell('control', 'opened', await answers.start());
    } else if (got.state !== 'same' || before !== 'same') publish();
  } catch (err) { log('not updated from Drive', String(err)); } finally { looking = false; }
}

// ── windows ──────────────────────────────────────────────────────────────
const ready = {};      // the page has said it is there
function make(who) {
  const w = new BrowserWindow({
    title: { control: 'Ramba Player', wall: 'Wall', prompter: 'Teleprompter', engine: 'Sound' }[who], show: false, backgroundColor: '#000000',
    ...(who === 'control' ? { width: 1180, height: 820, minWidth: 900, backgroundColor: '#130f2e' } : { frame: false, skipTaskbar: true, width: 960, height: 540 }),
    webPreferences: { preload: path.join(HERE, 'preload.cjs'), sandbox: true, contextIsolation: true, backgroundThrottling: false, devTools: !app.isPackaged, spellcheck: false },
  });
  windows[who] = w; born[who] = Date.now(); w.removeMenu?.(); w.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  w.webContents.on('will-navigate', (e) => e.preventDefault());
  w.webContents.on('before-input-event', (event, input) => keys(event, input));
  w.webContents.on('render-process-gone', (_e, why) => { if (!quitting) { log(who, 'fell over:', why.reason); bring(who); } });
  w.on('close', (e) => {
    if (quitting) return;
    if (who === 'control' && !onStage) { quit(); return; }
    e.preventDefault();       // nothing on the stage closes by an accident of the keyboard
  });
  w.on('query-session-end', (e) => { if (onStage) { e.preventDefault(); log('Windows wanted to shut down; held back'); } });
  w.on('blur', () => { if (escape) letGo(); if (onStage && who === 'prompter') setTimeout(() => { if (onStage && windows.prompter === w && !w.isDestroyed() && w.isVisible() && !w.isFocused()) w.focus(); }, 300); });
  w.on('unresponsive', () => { log(who, 'does not answer'); if (who === 'wall' || who === 'prompter') w.webContents.forcefullyCrashRenderer(); });
  w.on('closed', () => { if (!quitting && windows[who] === w) bring(who); });
  w.loadURL(`app://player/${who}.html`);
  if (who === 'control') w.once('ready-to-show', () => { if (!onStage) w.show(); });
  return w;
}
const again = {};
function bring(who) {
  ready[who] = false;
  // The first time at once; a window that keeps falling over is given a moment more every time.
  const list = (again[who] = (again[who] || []).filter((t) => Date.now() - t < 60_000)); list.push(Date.now());
  setTimeout(() => {
    if (quitting) return;
    const old = windows[who]; windows[who] = null; if (old && !old.isDestroyed()) old.destroy();
    make(who); place();
  }, Math.min(5000, 250 * (list.length - 1)));
}
let where = {};
function place() {
  const all = screen.getAllDisplays(); const screens = all.map(describe);
  where = assign(screens, settings.screens, screen.getPrimaryDisplay().id);
  for (const who of ['prompter', 'wall']) {
    const w = windows[who]; const to = onStage && where[who] && all.find((d) => d.id === where[who].id);
    if (!w || w.isDestroyed()) continue;
    if (!to) { w.setFullScreen(false); w.hide(); continue; }
    const { bounds } = to; const now = w.getBounds();
    if (!w.isVisible() || ['x', 'y', 'width', 'height'].some((k) => now[k] !== bounds[k])) {
      w.setFullScreen(false); w.setBounds(bounds); w.showInactive(); w.setBounds(bounds); w.setFullScreen(true);
    }
    w.setAlwaysOnTop(true, 'screen-saver');
  }
  if (onStage) {
    const missing = ['prompter', 'wall'].filter((r) => settings.screens[r] && !where[r]);
    alarm('screens', missing.length ? `${missing.map((m) => (m === 'wall' ? 'The LED wall' : 'The teleprompter')).join(' and ')} is not connected` : null);
    (windows.prompter?.isVisible() ? windows.prompter : windows.wall)?.focus();
  }
  publish();
}

function goOnStage(index = state.index, at = null, hold = index === 0 && at === null) {
  if (!show) return;
  letGo(); leaving = false; onStage = true; holding = hold; rmSync(CLOSED, { force: true });
  state = at === null ? { ...machine.start(show.songs, index) } : { ...machine.start(show.songs, index), phase: 'playing', since: performance.now() };
  log('ON STAGE', show.name, `song ${index + 1}`, at === null ? '' : `at ${at.toFixed(1)} s`);
  if (awake === null) awake = powerSaveBlocker.start('prevent-display-sleep');
  place(); windows.control?.hide(); first();
  follow('select'); if (at !== null) follow('play', at);
}
function offStage() {
  if (!onStage || state.phase === 'playing' || state.phase === 'stopping') return;
  letGo(); leaving = false; onStage = false; log('OFF STAGE'); alarms.clear();
  if (awake !== null) { powerSaveBlocker.stop(awake); awake = null; }
  place(); windows.control?.show(); windows.control?.focus(); saveState();
}
/** The Exit button: out of the show, whatever it is doing. A song that plays fades out first. */
let leaving = false;
function leave() {
  if (!onStage) return;
  log('exit'); if (state.phase === 'playing') act('stop', 0, 'Exit');
  if (state.phase !== 'stopping') { offStage(); return; }
  leaving = true;      // `songEnded` goes on from here; when the sound says nothing any more, so do we
  setTimeout(() => { if (leaving && onStage) { log('the sound did not say it stopped'); songEnded(); } }, 6000);
}
/** Our programs go first on this computer. */
function first() {
  for (const p of [process.pid, ...app.getAppMetrics().map((m) => m.pid)]) try { os.setPriority(p, os.constants.priority.PRIORITY_HIGH); } catch { /* not allowed: it plays all the same */ }
}

// ── the keyboard: the spare for the footswitch ───────────────────────────
let escape = null;
/** Esc is not held any more. The key may come up in another window, or in none that is ours. */
function letGo() { clearTimeout(escape); escape = null; tell('prompter', 'holding', false); }
function keys(event, input) {
  if (!onStage) return;
  const k = input.key;
  if (k === 'Escape') {
    if (input.type === 'keyDown' && !input.isAutoRepeat && !escape) { escape = setTimeout(() => { letGo(); if (state.phase === 'playing') act('stop', 0, 'Esc'); else offStage(); }, 1500); tell('prompter', 'holding', true); }
    if (input.type === 'keyUp') letGo();
  }
  if (input.type === 'keyDown' && !input.isAutoRepeat) {
    let did = k === 'Escape';
    if ([' ', 'Enter', 'PageDown'].includes(k)) did = act('go', 0, 'key');
    else if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(k)) did = act('back', 0, 'key');
    else if (['ArrowRight', 'ArrowDown'].includes(k)) did = act('next', 0, 'key');
    else if (k === 'b' || k === 'B') { tell('wall', 'dark'); did = true; }
    if (!did) tell('prompter', 'hint');      // somebody looks for the way out
  }
  event.preventDefault();      // no F11, no Alt+F4, no Ctrl+W
}

// ── what the windows say ─────────────────────────────────────────────────
ipcMain.on('gig', (event, name, data) => {
  const who = PAGES.find((p) => windows[p]?.webContents === event.sender);
  if (!who) return;
  if (name === 'ready') {
    ready[who] = true; tell(who, 'view', view());
    if (who === 'engine') {
      tell('engine', 'show', { ...view(), index: state.index });
      // The sound fell over in the middle of a song: on again, where the band is by now.
      if (onStage && state.phase === 'playing' && !show.songs[state.index].silent) {
        // Not one message yet since the tap: then from the start.
        const at = heard.running ? heard.at + (performance.now() - heard.when) / 1000 : 0;
        if (at < (lengthOf(show.songs[state.index]) ?? Infinity)) { log('sound again at', at.toFixed(2)); follow('play', at); } else songEnded();
      } else if (state.phase === 'stopping') songEnded();
      if (onStage) first();
    } else tell(who, 'clock', { ...heard, at: heard.running ? heard.at + (performance.now() - heard.when) / 1000 : heard.at });
  }
  if (who === 'engine') {
    // Before it is ready it only knows that nothing plays, and that is not news about the song.
    if (name === 'clock' && ready.engine) {
      if (data.running && data.index !== state.index && data.index === state.index + 1 && show.songs[state.index].run_on) songEnded();
      heard = { ...data, when: performance.now() }; tell('wall', 'clock', data); tell('prompter', 'clock', data); tell('control', 'clock', data);
    }
    if (name === 'ended') { heard = { ...heard, running: false }; songEnded(); }
    if (name === 'says') { engineSays = { ...engineSays, ...data }; tell('control', 'engine', engineSays); }
    if (name === 'alarm') alarm(data.id, data.text);
    if (name === 'levels' && show && data.id === show.id) { measured = data.levels; write(path.join(SHOWS, show.id, 'levels.json'), measured); publish(); }
    if (name === 'tried') answered?.(data);
    if (name === 'gesture' && onStage) act(data, 0, 'foot');
    if (name === 'log') log('sound:', data);
  }
  if (who === 'prompter' && name === 'leave') leave();
  if (who === 'control' && name === 'engine') tell('engine', data.name, data.data);
});

const FREE = 5e9;
const answers = {
  async start() { return { ...view(), engine: engineSays, damaged, checks, programs: programs(), facts: facts(), checkNow: process.argv.includes('--check'), shows: await library.list(SHOWS), screens: screens(), version: app.getVersion(), windows: process.platform === 'win32' }; },
  async open(file) {
    let from = typeof file === 'string' ? file : null;
    if (!from) {
      const got = await dialog.showOpenDialog(windows.control, { title: 'Open a show', filters: [{ name: 'Ramba show', extensions: ['rambashow'] }], properties: ['openFile'] });
      [from] = got.filePaths; if (!from) return null;
    }
    return openShow(from);
  },
  async choose(id) {
    const next = await library.load(SHOWS, id);
    // An earlier one, chosen by hand, has to stay.
    if (next) { const newest = (await library.list(SHOWS))[0]; settings.freeze = !!newest && newest.id !== id; await useShow(next); }
    return answers.start();
  },
  async forget(id) { if (/^[0-9a-f]{16}$/.test(id) && id !== show?.id) await rm(path.join(SHOWS, id), { recursive: true, force: true }); return answers.start(); },
  async settings(change) {
    const allowed = Object.keys(settings).filter((k) => k !== 'show');
    settings = { ...settings, ...Object.fromEntries(Object.entries(change).filter(([k]) => allowed.includes(k))) }; saveSettings();
    if ('autostart' in change && app.isPackaged) app.setLoginItemSettings({ openAtLogin: settings.autostart, args: ['--at-start'] });
    tell('engine', 'settings', view()); if ('screens' in change) place(); publish(); if ('freeze' in change || 'driveFolder' in change) keepUp(); return answers.start();
  },
  async stage(index) { goOnStage(Number.isInteger(index) ? index : 0); },
  /** The picture or film for the wall while the band walks on. Copied here: no Drive, no stick. */
  async holding(remove) {
    if (onStage) throw new Error('Not during the show.');
    let next = null;
    if (remove !== true) {
      const got = await dialog.showOpenDialog(windows.control, { title: 'Holding picture or film', filters: [{ name: 'Picture or film', extensions: ['jpg', 'jpeg', 'png', 'webp', 'mp4', 'webm'] }], properties: ['openFile'] });
      const [from] = got.filePaths; if (!from) return null;
      next = { file: `holding-${Date.now()}${path.extname(from).toLowerCase()}`, name: path.basename(from) };
      await copyFile(from, path.join(DATA, next.file));
    }
    const old = settings.holding?.file; settings.holding = next; saveSettings();
    if (old) await rm(path.join(DATA, old), { force: true });
    publish(); return answers.start();
  },
  async gigmode(what) {
    if (process.platform !== 'win32') throw new Error('This only works on Windows.');
    if (onStage) throw new Error('Not during the show.');
    if (!['Check', 'On', 'Off'].includes(what)) throw new Error('No such thing.');
    mkdirSync(SHOWS, { recursive: true }); busy = what; log('gig mode', what);
    try { checks = await gigmode(what, { script, userData: DATA, programData: PROGRAM_DATA, shows: SHOWS, keepNetwork: settings.keepNetwork }); } finally { busy = ''; }
    log('gig mode', what, checks.filter((c) => !c.ok).map((c) => `${c.id}: ${c.detail}`));
    return { checks };
  },
  /** The prerequisites check: how Windows is set, and what else runs. Only when somebody asks. */
  async check() {
    if (onStage) throw new Error('Not during the show.');
    const say = (text) => tell('control', 'step', text); const real = process.platform === 'win32';
    checking = true;
    try {
    say('1 of 4: the files'); files = await lookAtFiles((n, all) => say(`1 of 4: the files in Google Drive, ${n} of ${all}`));
    if (real) { say('2 of 4: the settings of Windows'); await answers.gigmode('Check'); say('3 of 4: every program that runs. Leave the computer alone meanwhile'); found = await processes(LOOK, 15, SHOWS); }
    say('4 of 4: the sound and the pedal'); trial = await tryOut();
    const all = programs(); log('prerequisites check', found ? `${found.processes.length} programs, drivers ${found.drivers} %` : '', (all || []).filter((p) => p.level !== 'fine').map((p) => `${p.key}: ${p.why}`), facts().filter((f) => f.level !== 'ok').map((f) => `${f.title}. ${f.text}`), trial);
    return { checks, programs: all, facts: facts() };
    } finally { checking = false; }
  },
  async driveFolder() {
    const got = await dialog.showOpenDialog(windows.control, { title: 'The folder Rambass Live of Google Drive on this computer', properties: ['openDirectory'] });
    if (!got.filePaths[0]) return null;
    const dir = await drive.root(got.filePaths[0]); if (!dir) throw new Error('This is not the folder Rambass Live: it has a folder Songs in it.');
    settings.driveFolder = dir; saveSettings(); await keepUp(); return answers.start();
  },
  async close(keys) {
    if (onStage) throw new Error('Not during the show.');
    const mine = (programs() || []).filter((p) => keys.includes(p.key) && p.close);
    log('close', mine.map((p) => p.key)); await close(mine.map((p) => p.key)); found = await processes(LOOK, 3, SHOWS);
    return { programs: programs(), facts: facts(), left: programs().filter((p) => keys.includes(p.key)).map((p) => p.title) };
  },
  async computer() {
    const disk = await statfs(DATA).catch(() => null); const free = disk ? disk.bavail * disk.bsize : null;
    return { battery: powerMonitor.isOnBatteryPower(), memory: os.freemem(), disk: free, days: os.uptime() / 86400, saved: existsSync(path.join(PROGRAM_DATA, 'gig-before-machine.json')) || existsSync(path.join(DATA, 'gig-before-user.json')), low: free !== null && free < FREE };
  },
  async which() {      // a big name on each screen for a few seconds
    const all = screen.getAllDisplays(); const list = [];
    for (const [i, d] of all.entries()) {
      const w = new BrowserWindow({ ...d.bounds, frame: false, skipTaskbar: true, focusable: false, show: false, backgroundColor: '#130f2e', webPreferences: { sandbox: true } });
      w.setAlwaysOnTop(true, 'screen-saver'); w.loadURL(`app://player/which.html#${i + 1}`); w.once('ready-to-show', () => w.showInactive()); list.push(w);
    }
    setTimeout(() => list.forEach((w) => w.destroy()), 4000);
  },
  async log() { await shell.openPath(LOG); },
  // A newer player: only when somebody presses the button, never by itself and never during a show.
  async lookForPlayer() {
    if (onStage) throw new Error('Not during the show.');
    newest = await newPlayer.look(newPlayer.site(process.env), app.getVersion()); log('newest player', newest.version, 'this one', app.getVersion());
    return { newest };
  },
  async installPlayer() {
    if (onStage || checking || looking) throw new Error(onStage ? 'Not during the show.' : 'The player is looking at files right now. Try again in a minute.');
    if (process.platform !== 'win32' || !app.isPackaged) throw new Error('This only works in the installed player.');
    if (!newest?.newer) throw new Error('There is no newer version.');
    checking = true;      // no new show is taken in meanwhile
    try {
      const file = await newPlayer.fetchSetup(newPlayer.site(process.env), newest, path.join(DATA, 'update'), (p) => tell('control', 'step', `Downloading version ${newest.version}: ${Math.round(p * 100)} %`));
      if (onStage) throw new Error('Not during the show.');
      tell('control', 'step', 'Say yes to the question of Windows. The player closes, and opens again by itself'); log('install', newest.version);
      await new Promise((done, no) => { execFile('powershell.exe', newPlayer.install(file), { windowsHide: true }, (err) => (err ? no(new Error('It was not installed: Windows did not get a yes. Nothing was changed.')) : done())); });
      quit(); return null;
    } finally { checking = false; }
  },
};
/** The show's own files read again, and the folder Google Drive syncs compared with the show. */
async function lookAtFiles(tell_) {
  if (!show) return null;
  const mine = show; damaged = await library.verify(path.join(SHOWS, mine.id), mine);
  const out = { damaged, count: mine.songs.reduce((n, s) => n + Object.keys(s.files || {}).length, 0), drive: mine.drive && true, before: settings.driveRight[mine.id] || '' };
  if (mine.drive === null) out.drive = null;
  if (!out.drive) return out;
  out.folder = await drive.find(settings.driveFolder, app.getPath('home')); if (!out.folder) return out;
  out.list = await drive.compare(out.folder, mine.drive, tell_);
  // Drive is closed for the gig, and with it its folder may go: that it was right is remembered.
  if (out.list.every((x) => x.state === 'ok')) settings.driveRight = { [mine.id]: new Date().toLocaleString() }; else delete settings.driveRight[mine.id];
  saveSettings(); return out;
}
const facts = () => (trial || found ? [{ id: 'version', title: `Ramba Player ${app.getVersion()}`, level: 'ok', text: 'The spare computer should have the same one.' }, ...filed(files), ...tried(trial, settings), ...machineFacts(found?.facts, settings)] : null);
/** The engine tries the sound and the pedal; null when it says nothing. */
let answered = null;
const tryOut = () => new Promise((done) => { const late = setTimeout(() => done(null), 40_000); answered = (data) => { clearTimeout(late); done(data); }; tell('engine', 'prerequisites'); });
const programs = () => found && judge(found, { own: process.execPath, fine: settings.fine });
const screens = () => { const all = screen.getAllDisplays(); const list = all.map(describe); return { list, now: assign(list, settings.screens, screen.getPrimaryDisplay().id) }; };
async function openShow(from) {
  mkdirSync(SHOWS, { recursive: true }); let last = 0;
  const next = await library.take(from, SHOWS, (part) => { if (Date.now() - last > 100) { last = Date.now(); tell('control', 'taking', part); } });
  log('show opened', next.name, next.id); await useShow(next); return answers.start();
}
ipcMain.handle('gig', async (event, name, data) => {
  if (windows.control?.webContents !== event.sender || !Object.hasOwn(answers, name)) return null;
  try { return { ok: await answers[name](data) }; } catch (err) { log('ERROR', name, String(err)); return { error: err.message || String(err) }; }
});

// ── files for the windows ────────────────────────────────────────────────
const inside = (root, rest) => { const p = path.normalize(path.join(root, decodeURIComponent(rest))); return p.startsWith(root + path.sep) ? p : null; };
const CSP = "default-src 'self'; img-src 'self' show: blob:; media-src blob:; connect-src 'self' show:; style-src 'self' 'unsafe-inline'; font-src 'self'; object-src 'none'; base-uri 'none'";
function serve() {
  const send = async (file, headers = {}) => {
    if (!file || !existsSync(file)) return new Response('', { status: 404 });
    const got = await net.fetch(pathToFileURL(file).toString()); const h = new Headers(got.headers);
    const type = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html; charset=utf-8', '.woff2': 'font/woff2' }[path.extname(file)];
    if (type) h.set('Content-Type', type);
    for (const [k, v] of Object.entries(headers)) h.set(k, v);
    return new Response(got.body, { status: 200, headers: h });
  };
  protocol.handle('app', (req) => {
    const { pathname } = new URL(req.url); const rest = pathname.slice(1);
    if (rest.startsWith('shared/')) return send(inside(shared, rest.slice(7)));
    if (rest === 'holding') return send(settings.holding ? inside(DATA, settings.holding.file) : null);
    if (rest.startsWith('lib/')) return send(inside(path.join(HERE, 'lib'), rest.slice(4)));
    return send(inside(path.join(HERE, 'ui'), rest), { 'Content-Security-Policy': CSP });
  });
  protocol.handle('show', (req) => {
    const { hostname, pathname } = new URL(req.url);
    return send(show && hostname === show.id ? inside(path.join(SHOWS, show.id), pathname.slice(1)) : null, { 'Access-Control-Allow-Origin': 'app://player' });
  });
  // The player never talks to the network: not for updates, not for anything.
  session.defaultSession.setSpellCheckerEnabled(false); if (process.platform !== 'darwin') session.defaultSession.setSpellCheckerLanguages([]);
  session.defaultSession.webRequest.onBeforeRequest((d, done) => done({ cancel: !/^(app|show|blob|data|devtools|file):/.test(d.url) }));
  const mine = (url) => (url || '').startsWith('app://player');
  session.defaultSession.setPermissionCheckHandler((_wc, _what, origin) => mine(origin));
  session.defaultSession.setPermissionRequestHandler((wc, _what, done) => done(mine(wc.getURL())));
}

// ── start and end ────────────────────────────────────────────────────────
function quit() { quitting = true; try { writeFileSync(CLOSED, ''); } catch { /* */ } saveState(true); log('closed'); app.quit(); }
function watch() {
  rmSync(CLOSED, { force: true });
  if (process.env.RAMBA_PLAYER_NO_WATCHDOG) return;
  const args = app.isPackaged ? [] : [HERE, ...process.argv.slice(1).filter((a) => a.startsWith('--') && a !== '--again')];
  spawn(process.execPath, [path.join(HERE, 'watchdog.js'), String(process.pid), CLOSED, process.execPath, ...args], { detached: true, stdio: 'ignore', env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' } }).unref();
}
const wantedFile = (argv) => argv.find((a) => a.endsWith('.rambashow') && existsSync(a));

if (!app.requestSingleInstanceLock()) { quitting = true; app.quit(); } else {
  app.on('second-instance', (_e, argv) => {
    if (onStage) return;
    windows.control?.show(); windows.control?.focus();
    const file = wantedFile(argv); if (file) openShow(file).then((s) => tell('control', 'opened', s), (err) => tell('control', 'failed', err.message));
  });
  app.on('window-all-closed', () => {});
  app.on('child-process-gone', (_e, d) => log(d.type, d.name || '', 'fell over:', d.reason));
  app.whenReady().then(async () => {
    log('started', app.getVersion(), `pid ${process.pid}`, process.argv.slice(1).join(' ')); serve(); watch();
    const saved = read(STATE, null); const came = process.argv.includes('--again');
    // One crash is an accident. Three in a minute, and coming back in the middle of a song would only
    // make it worse: then it waits at that song.
    const crashes = came ? [...read(path.join(DATA, 'crashes.json'), []).filter((t) => Date.now() - t < 60_000), Date.now()] : [];
    write(path.join(DATA, 'crashes.json'), crashes);
    const id = saved?.onStage ? saved.show : settings.show; const next = await library.load(SHOWS, id);
    const back = next && saved?.onStage && saved.show === next.id ? machine.resume(crashes.length > 3 ? { ...saved, phase: 'waiting' } : saved, next.songs, Date.now()) : null;
    const stage = next && ((came && saved?.onStage) || (process.argv.includes('--at-start') && settings.autostart));
    if (next) {      // what is checked file by file has to wait when the band is in the middle of a song
      show = next; measured = read(path.join(SHOWS, next.id, 'levels.json')); state = machine.start(next.songs, back?.index || 0);
      if (!stage) library.verify(path.join(SHOWS, next.id), next).then((d) => { damaged = d; tell('control', 'damaged', d); });
    }
    onStage = !!stage; PAGES.forEach(make);
    if (stage) {
      const at = back?.at ?? null; const late = Date.now();
      goOnStage(back?.index || 0, null, back ? !!saved.holding : true);
      if (at !== null) { state = { ...state, phase: 'playing', since: performance.now() }; heard = { at: at + (Date.now() - late) / 1000, running: true, index: state.index, when: performance.now() }; log('on again at', heard.at.toFixed(1)); publish(); }
    } else { const file = wantedFile(process.argv); if (file) openShow(file).then((s) => tell('control', 'opened', s), (err) => tell('control', 'failed', err.message)); }
    for (const e of ['display-added', 'display-removed', 'display-metrics-changed']) screen.on(e, () => { log(e); setTimeout(place, 400); tell('control', 'screens', screens()); });
    powerMonitor.on('on-battery', () => alarm('power', 'The power is out: running on the battery')); powerMonitor.on('on-ac', () => alarm('power', null));
    powerMonitor.on('suspend', () => log('the computer goes to sleep')); powerMonitor.on('resume', () => log('the computer woke up'));
    setInterval(() => { if (onStage) saveState(); }, 1000);
    setTimeout(keepUp, 3000); setInterval(keepUp, 60_000);
    // A song that should long be over and a sound that says nothing: start the sound again.
    setInterval(() => {
      const w = windows.engine; if (!onStage || !w || !heard.running) return;
      const quiet = performance.now() - heard.when; const left = (lengthOf(show.songs[state.index]) ?? Infinity) - heard.at;
      if (quiet > 5000 && quiet / 1000 > left + 3) { log('the sound does not answer; starting it again'); w.webContents.forcefullyCrashRenderer(); }
    }, 1000);
  });
}
