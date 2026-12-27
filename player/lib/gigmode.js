// Runs windows/gigmode.ps1 and says in plain words how the computer is. Only used while no song
// plays: starting PowerShell costs the computer more than the whole player does.
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

/** What each group is called, in the order of the screen. `hand`: the player cannot do it. */
export const TITLES = {
  sleep: ['It never goes to sleep', 'The screens stay on, the USB ports stay awake, and the power button does nothing.'],
  speed: ['Full speed', 'Game Mode off, USB ports awake, and shutting down really shuts down.'],
  updates: ['No updates', 'Windows, the Store and the browsers do not look for updates.'],
  indexing: ['No indexing', 'Windows does not read through the files for its search.'],
  maintenance: ['No clean-up jobs', 'No disk clean-up, no reports, no automatic maintenance.'],
  antivirus: ['No virus scan by itself', 'The protection stays on. It only starts no scan of its own, and leaves the show files alone.'],
  notifications: ['No notifications', 'Nothing slides in over the screens.'],
  popups: ['No questions from Windows', 'No tips, no "finish setting up", no error windows.'],
  sounds: ['No sounds of Windows', 'No dings through the PA.'],
  screensaver: ['No screen saver', ''],
  network: ['No network', 'As good as airplane mode: no cable, no Wi-Fi, no Bluetooth. The player needs none.'],
  programs: ['Nothing else open', 'Close what is named here.'],
  restart: ['Windows is not waiting to restart', 'Restart now, long before the gig.'],
};
export const BY_HAND = new Set(['restart']);

const quote = (s) => `'${String(s).replaceAll("'", "''")}'`;
/** The whole call as PowerShell takes it without caring about spaces and quotes. Pure. */
export function command(script, { act, scope, out, saved, shows, keepNetwork }) {
  const text = `& ${quote(script)} -Do ${quote(act)} -Scope ${quote(scope)} -Out ${quote(out)} -Saved ${quote(saved)} -Shows ${quote(shows)}${keepNetwork ? ' -KeepNetwork' : ''}`;
  return Buffer.from(text, 'utf16le').toString('base64');
}

/** `[{id, title, text, ok, detail, hand}]` from what the script wrote for both scopes. Pure. */
export function lines(...parts) {
  const all = parts.flat().filter((r) => TITLES[r.id]);
  return Object.keys(TITLES).flatMap((id) => {
    const mine = all.filter((r) => r.id === id);
    if (!mine.length) return [];
    return [{ id, title: TITLES[id][0], text: TITLES[id][1], ok: mine.every((r) => r.ok), detail: mine.map((r) => r.detail).filter(Boolean).join('; '), hand: BY_HAND.has(id) }];
  });
}

const run = (args) => new Promise((done, fail) => {
  const p = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', ...args], { windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] });
  let said = ''; p.stderr.on('data', (d) => { said += d; });
  p.on('error', fail); p.on('close', (code) => (code ? fail(new Error(said.trim().split('\n')[0] || `PowerShell ended with ${code}`)) : done()));
});

/** What runs here and how hard it works, as `lib/processes.js` takes it. About 15 seconds. */
export async function processes(script, seconds = 15, shows = '') {
  const tmp = await mkdtemp(path.join(os.tmpdir(), 'ramba-look-'));
  try { const out = path.join(tmp, 'p.json'); await run(['-File', script, '-Out', out, '-Seconds', String(seconds), '-Shows', shows]); return JSON.parse(await readFile(out, 'utf8')); } finally { await rm(tmp, { recursive: true, force: true }); }
}
const NAME = /^[^\\/:*?"<>|\0']{1,120}\.exe$/i;
/** Quit programs completely. One with a window is asked first, so nothing somebody works on is lost:
 *  while it still shows a window after that (a question to save), it is left alone. One that only
 *  hides next to the clock then, as Teams does, is ended. */
export async function close(names) {
  if (!names.length || names.some((n) => !NAME.test(n))) throw new Error('No such program.');
  const list = names.map((n) => quote(n.replace(/\.exe$/i, ''))).join(',');
  await run(['-Command', `$n = @(${list}); $w = @(Get-Process -Name $n -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 }); $w | ForEach-Object { [void]$_.CloseMainWindow() }; if ($w.Count) { Start-Sleep -Seconds 4 }; foreach ($one in $n) { $p = @(Get-Process -Name $one -ErrorAction SilentlyContinue); if (-not @($p | Where-Object { $_.MainWindowHandle -ne 0 }).Count) { $p | Stop-Process -Force -ErrorAction SilentlyContinue } }; Start-Sleep -Milliseconds 1000; exit 0`]);
}

/** `act`: 'Check', 'On' or 'Off'. */
export async function gigmode(act, { script, userData, programData, shows, keepNetwork = false, elevate = true }) {
  const tmp = await mkdtemp(path.join(os.tmpdir(), 'ramba-gig-'));
  const one = async (scope) => {
    const out = path.join(tmp, `${scope}.json`);
    const saved = path.join(scope === 'User' ? userData : programData, `gig-before-${scope.toLowerCase()}.json`);
    const code = command(script, { act, scope, out, saved, shows, keepNetwork });
    if (scope === 'Machine' && act !== 'Check' && elevate) {
      // The usual question of Windows. Saying no is an error here, and nothing has changed.
      const inner = `$p = Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList '-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-EncodedCommand','${code}'; exit $p.ExitCode`;
      await run(['-Command', inner]);
    } else await run(['-EncodedCommand', code]);
    return JSON.parse(await readFile(out, 'utf8'));
  };
  try {
    // The machine first: its question can be answered with no, and then nothing at all is changed.
    const machine = await one('Machine'); const user = await one('User');
    return lines(user, machine);
  } finally { await rm(tmp, { recursive: true, force: true }); }
}
