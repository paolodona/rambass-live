// On the Windows of GitHub only: the installed player is told of a newer version, which is the same
// installer under another number. It has to download it, install it over itself and be open again.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { _electron } from 'playwright-core';

const dist = path.resolve(import.meta.dirname, '..', 'dist'); const setup = readFileSync(path.join(dist, readdirSync(dist).find((f) => /^Ramba-Player-Setup-.*\.exe$/.test(f))));
const exe = path.join(process.env.ProgramFiles, 'Ramba Player', 'Ramba Player.exe'); const data = mkdtempSync(path.join(os.tmpdir(), 'ramba update '));
const server = http.createServer((q, r) => { console.log('asked', q.url); if (q.url === '/player.json') r.end(JSON.stringify({ version: '99.0.0', bytes: setup.length, sha256: createHash('sha256').update(setup).digest('hex') })); else r.end(setup); });
await new Promise((done) => { server.listen(0, '127.0.0.1', done); });
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const until = async (what, fn, ms) => { const end = Date.now() + ms; while (Date.now() < end) { try { const v = await fn(); if (v) return v; } catch { /* not yet */ } await wait(500); } throw new Error(what); };
// The program itself, not its helpers: those have a --type.
const running = () => JSON.parse(execFileSync('powershell.exe', ['-NoProfile', '-Command', "ConvertTo-Json -Compress @(Get-CimInstance Win32_Process -Filter \"Name='Ramba Player.exe'\" | Where-Object { $_.CommandLine -notmatch '--type=|watchdog' } | ForEach-Object { [int]$_.ProcessId })"], { encoding: 'utf8' }).trim() || '[]');
const log = () => [path.join(data, 'log.txt'), path.join(process.env.APPDATA, 'Ramba Player', 'log.txt')].filter((f) => existsSync(f)).map((f) => `${f}\n${readFileSync(f, 'utf8')}`).join('\n');
try {
  await until('the player of the step before is closed', () => !running().length, 30_000);
  const age = statSync(exe).ctimeMs;
  const app = await _electron.launch({ executablePath: exe, env: { ...process.env, RAMBA_PLAYER_DATA: data, RAMBA_PLAYER_SITE: `http://127.0.0.1:${server.address().port}` } });
  const page = await until('the window', () => app.windows().find((w) => w.url().endsWith('/control.html')), 30_000); const old = await app.evaluate(() => process.pid);
  await page.click('nav >> text=Player'); await page.click('text=Look for a new version'); await page.click('text=Install version 99.0.0');
  await until('the old one closed', () => !running().includes(old), 90_000); console.log('the old one closed');
  const next = await until('the new one opened', () => running().find((p) => p !== old), 180_000); await wait(5000);
  assert.ok(running().includes(next), 'and it stays open'); assert.notEqual(statSync(exe).ctimeMs, age, 'it is another file');
  console.log('UPDATED'); console.log(log());
  for (const dir of [data, path.join(process.env.APPDATA, 'Ramba Player')]) if (existsSync(dir)) writeFileSync(path.join(dir, 'closed'), '');
  for (const p of running()) process.kill(p);
} catch (err) { console.error(err); console.log(running(), log()); process.exitCode = 1; }
process.exit();
