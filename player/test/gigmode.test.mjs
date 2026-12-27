import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { command, gigmode, lines, TITLES } from '../lib/gigmode.js';

const script = path.resolve(import.meta.dirname, '..', 'windows', 'gigmode.ps1');

test('the call survives spaces and quotes in a name', () => {
  const text = Buffer.from(command(script, { act: 'On', scope: 'User', out: "C:\\O'Neil\\a b.json", saved: 'x', shows: 'y', keepNetwork: true }), 'base64').toString('utf16le');
  assert.match(text, /-Out 'C:\\O''Neil\\a b\.json'/); assert.match(text, /-KeepNetwork$/);
});

test('two halves of one thing are one line, and it is only right when both are', () => {
  const got = lines([{ id: 'popups', ok: true, detail: '' }], [{ id: 'updates', ok: false, detail: 'wuauserv can start' }, { id: 'updates', ok: true, detail: '' }, { id: 'odd', ok: false }]);
  assert.deepEqual(got.map((l) => [l.id, l.ok, l.detail]), [['updates', false, 'wuauserv can start'], ['popups', true, '']]);
});

test('Windows PowerShell can read the script, and every group it names has words', () => {
  const text = readFileSync(script, 'latin1');
  assert.ok(!/[^\x00-\x7f]/.test(text));
  for (const [, id] of text.matchAll(/(?:Wrong|Try-It) '(\w+)'/g)) assert.ok(TITLES[id], id);
  for (const [, id] of text.matchAll(/^\s*@\('(\w+)', '(?:HK|\\|\w)/gm)) if (!/^SUB_/.test(id)) assert.ok(TITLES[id], id);
});

// Only on a Windows that belongs to nobody: the build machine (.github/workflows/player.yml).
test('on, twice, and off again leaves Windows exactly as it was', { skip: process.env.RAMBA_GIGMODE_TEST !== 'yes' && 'needs a Windows to spare', timeout: 280_000 }, async () => {
  const look = () => execFileSync('powershell.exe', ['-NoProfile', '-Command', [
    'powercfg /getactivescheme', "Get-CimInstance Win32_Service | Where-Object Name -in 'wuauserv','UsoSvc','BITS','DoSvc','WSearch','SysMain','DiagTrack','WerSvc','MapsBroker','edgeupdate','edgeupdatem' | Sort-Object Name | ForEach-Object { \"$($_.Name) $($_.StartMode)\" }",
    "foreach ($k in 'HKCU:\\Control Panel\\Desktop','HKCU:\\Control Panel\\Accessibility\\StickyKeys','HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\PushNotifications','HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU','HKCU:\\Software\\Microsoft\\GameBar','HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Power') { if (Test-Path $k) { $i = Get-Item $k; foreach ($n in ($i.GetValueNames() | Sort-Object)) { \"$k $n $($i.GetValue($n))\" } } }",
    "Get-ChildItem 'HKCU:\\AppEvents\\Schemes\\Apps' | Get-ChildItem | ForEach-Object { $c = Join-Path $_.PSPath '.Current'; if (Test-Path $c) { \"$($_.PSChildName) $((Get-Item $c).GetValue(''))\" } }",
    "Get-ScheduledTask -TaskPath '\\Microsoft\\Windows\\Defrag\\' | ForEach-Object { \"$($_.TaskName) $($_.State -eq 'Disabled')\" }",
    "Get-CimInstance -Namespace root/wmi -ClassName MSPower_DeviceEnable -ErrorAction SilentlyContinue | Where-Object InstanceName -match 'ROOT_HUB' | Sort-Object InstanceName | ForEach-Object { \"$($_.InstanceName) $($_.Enable)\" }",
    '[int](Get-MpPreference).ScanScheduleDay'].join('; ')], { encoding: 'utf8' })
    // Windows itself moves this one between the two, whenever it has nothing to fetch.
    .replace(/BITS (Auto|Manual)/, 'BITS can start');
  const dir = mkdtempSync(path.join(os.tmpdir(), 'gig mode ')); const where = { script, userData: dir, programData: dir, shows: dir, keepNetwork: true, elevate: false };
  const before = look();
  const first = await gigmode('Check', where); assert.equal(look(), before, 'looking changes nothing');
  assert.ok(first.some((l) => !l.ok));
  const on = await gigmode('On', where); await gigmode('On', where);
  console.log('ON', JSON.stringify(on.map((l) => [l.id, l.ok, l.detail]), null, 1));
  assert.notEqual(look(), before);
  for (const id of ['sleep', 'speed', 'indexing', 'notifications', 'popups', 'sounds', 'screensaver']) assert.ok(on.find((l) => l.id === id).ok, `${id}: ${on.find((l) => l.id === id).detail}`);
  const off = await gigmode('Off', where); console.log('OFF', JSON.stringify(off.filter((l) => !l.ok)));
  assert.equal(look(), before);
  for (const f of ['gig-before-user.json', 'gig-before-machine.json']) assert.ok(!existsSync(path.join(dir, f)), `${f} is left: ${existsSync(path.join(dir, f)) && readFileSync(path.join(dir, f))}`);
});
