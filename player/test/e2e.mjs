// The real program with a real show, and somebody kicking it. On Linux: xvfb-run -a npm run e2e.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { _electron } from 'playwright-core';

const here = path.resolve(import.meta.dirname, '..'); const data = mkdtempSync(path.join(os.tmpdir(), 'ramba player ')); const file = path.join(data, 'test.rambashow');
const python = process.platform === 'win32' ? 'python' : 'python3'; const pictures = process.env.RAMBA_PICTURES;
const made = spawnSync(python, [path.join(here, 'test', 'make_show.py'), file, path.join(here, '..', 'src')], { encoding: 'utf8' }); assert.equal(made.status, 0, made.stderr);
// A holding picture for the wall: one grey dot.
writeFileSync(path.join(data, 'holding-1.png'), Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkaPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64'));
writeFileSync(path.join(data, 'settings.json'), JSON.stringify({ driveFolder: path.join(data, 'Rambass Live'), holding: { file: 'holding-1.png', name: 'dot.png' } }));
// An earlier show as well: the list of shows is only there when there are two.
const earlier = path.join(data, 'shows', 'fedcba9876543210'); mkdirSync(earlier, { recursive: true }); writeFileSync(path.join(earlier, 'show.json'), JSON.stringify({ format: 1, id: 'fedcba9876543210', name: 'An earlier set', made: '2020-01-01T00:00:00Z', songs: [{ title: 'Old' }] }));
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const until = async (what, fn, ms = 15000) => { const end = Date.now() + ms; let last; while (Date.now() < end) { try { last = await fn(); if (last) return last; } catch (err) { last = err; } await wait(50); } throw new Error(`${what} (${last?.stack || JSON.stringify(last)})\n${log()}`); };
const log = () => (existsSync(path.join(data, 'log.txt')) ? readFileSync(path.join(data, 'log.txt'), 'utf8') : '');
const kill = (pid) => { try { process.kill(pid, 'SIGKILL'); } catch { /* gone already */ } };
const step = (t) => console.log(`${((Date.now() - began) / 1000).toFixed(1)} s  ${t}`); const began = Date.now();

const app = await _electron.launch({ args: [here, ...(process.platform === 'linux' ? ['--no-sandbox'] : []), file], env: { ...process.env, RAMBA_PLAYER_DATA: data, RAMBA_PLAYER_NO_FOLLOW: '1' } });
const page = (name) => app.windows().findLast((w) => w.url().endsWith(`/${name}.html`));
const state = () => JSON.parse(readFileSync(path.join(data, 'state.json'), 'utf8'));
const at = (index, phase) => until(`song ${index + 1} ${phase}`, () => { const s = state(); return s.index === index && s.phase === phase; });
const heard = () => page('engine').evaluate(() => { const { ctx, playing, index, phase } = window.taste(); return { now: ctx.currentTime, wall: Date.now(), index, phase, playing: playing.map((p) => ({ index: p.index, zero: p.zero, end: p.end })) }; });
const crash = (name) => app.evaluate(({ BrowserWindow }, n) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().endsWith(`/${n}.html`)).webContents.forcefullyCrashRenderer(), name);
const key = (keyCode, type) => app.evaluate(({ BrowserWindow }, [k, t]) => { const { webContents: w } = BrowserWindow.getAllWindows().find((x) => x.webContents.getURL().endsWith('/prompter.html')); for (const one of t ? [t] : ['keyDown', 'keyUp']) w.sendInputEvent({ type: one, keyCode: k }); }, [keyCode, type]);
let pids = [];
try {
  await until('the windows', () => ['control', 'engine', 'wall', 'prompter'].every(page));
  await until('the show in the window', async () => (await page('control').textContent('h1')) === 'The test show');
  await until('the loudness', () => existsSync(path.join(data, 'shows', '0123456789abcdef', 'levels.json')));
  const menu = (title) => page('control').click(`nav >> text=${title}`);
  await page('control').setViewportSize({ width: 1180, height: 820 });
  for (const [title, id] of [['Set list', 'songs'], ['Shows', 'show'], ['Setup', 'setup'], ['Gig check', 'check'], ['Player', 'player']]) {
    await menu(title); assert.equal((await page('control').textContent('nav [aria-current] span')), title);
    if (pictures) await page('control').screenshot({ path: path.join(pictures, `player-control-${id}.png`) });
  }
  step('the show is open and measured, and every screen of the menu opens');

  await menu('Shows');
  const bottom = async (what) => { const b = await page('control').locator(what).boundingBox(); return b.y + b.height; };
  assert.equal(await bottom('#show button:text("Open a show")'), await bottom('#show select'), 'the button lines up with the list of shows beside it');

  await menu('Gig check'); await page('control').click('text=Run the prerequisites check');
  await until('the prerequisites check', async () => /to put right|to look at|Ready for the gig/.test(await page('control').textContent('#check')), 90_000);
  const told = await page('control').textContent('#check'); assert.match(told, /No gap in the sound|gaps? in the sound/); step(`the prerequisites check: ${/\d+ gaps? in the sound|No gap in the sound/.exec(told)[0]}`);
  assert.match(told, /The show is whole: 6 files/); assert.match(told, /1 file not the same as in the show/); assert.match(told, /Due: Songs\/Test\/02 Due\/Audio\/backing\.wav/); step('one half synced file in the Drive folder was found');
  if (pictures) { await page('control').setViewportSize({ width: 1180, height: 1500 }); await page('control').screenshot({ path: path.join(pictures, 'player-check.png') }); }

  // Out again, more than once: the key comes up in another window than it went down in.
  const off = () => until('off the stage', () => state().onStage === false, 8000);
  const begin = async () => { await page('control').click('text=Start the show'); await until('on the stage', () => state().onStage === true); await until('the teleprompter', async () => (await page('prompter').textContent('.wait h1')) === 'Uno'); await wait(600); };
  for (let i = 0; i < 2; i += 1) { await begin(); await key('Escape', 'keyDown'); await wait(1700); await off(); }
  step('held Esc left the show, twice');
  await begin(); assert.match(await page('prompter').textContent('.wait'), /hold Esc to leave/i);
  await key('Space'); await at(0, 'playing'); await wait(700); await key('Space');
  await until('how to stop it', () => page('prompter').isVisible('text=Hold Esc to stop the song'), 2000);
  assert.equal(await page('prompter').isVisible('text=Exit'), false, 'no button until the mouse moves');
  await page('prompter').mouse.move(100, 100); await page('prompter').mouse.move(300, 200); await page('prompter').mouse.move(500, 300);
  await page('prompter').click('text=Exit'); if (pictures) await page('prompter').screenshot({ path: path.join(pictures, 'player-exit.png') }); await wait(300); assert.equal(state().phase, 'playing', 'one click stops no song');
  await page('prompter').click('text=Stop the song and leave'); await off(); step('the Exit button stopped the song and left the show');

  await page('control').click('text=Start the show');
  await until('the teleprompter', async () => (await page('prompter').textContent('.wait h1')) === 'Uno');
  if (pictures) await page('prompter').screenshot({ path: path.join(pictures, 'player-ready.png') });
  await until('the holding picture', () => page('wall').isVisible('.holding:not(.off) img'));
  await wait(600); await key('Space'); await at(0, 'playing');
  await until('the holding picture gone', async () => (await page('wall').locator('.holding.off').count()) === 1);
  step('the holding picture stood until the first song');
  await until('the count-in on the teleprompter', () => page('prompter').isVisible('.tp-count'), 2000);
  if (pictures) await page('prompter').screenshot({ path: path.join(pictures, 'player-count.png') });
  step('it counts in');
  await wait(800); await key('Space'); await wait(200); assert.equal(state().phase, 'playing', 'a second tap stops nothing');

  await until('the words', async () => (await page('wall').textContent('.words')).startsWith('Riga'), 6000).catch(async (err) => { console.log(await heard()); throw err; });
  await wait(300); if (pictures) for (const p of ['wall', 'prompter']) await page(p).screenshot({ path: path.join(pictures, `player-${p}.png`) });
  const before = await heard(); await crash('wall'); await crash('prompter');
  await until('wall and teleprompter back', async () => (await page('wall').textContent('.words')).startsWith('Riga') && (await page('prompter').textContent('.bar b')) === 'Uno', 6000);
  const after = await heard(); assert.equal(after.playing[0].zero, before.playing[0].zero, 'the sound never noticed');
  step('wall and teleprompter fell over and came back; the sound went on');

  const one = await heard(); await crash('engine');
  await until('the sound back', async () => (await heard()).playing.length === 1, 6000);
  const two = await heard(); const drift = (two.now - two.playing[0].zero) - (one.now - one.playing[0].zero) - (two.wall - one.wall) / 1000;
  assert.ok(Math.abs(drift) < 0.3, `back at the right place: ${drift.toFixed(3)} s off`);
  step(`the sound fell over and came back ${Math.round(drift * 1000)} ms from where it should be`);

  await at(1, 'waiting'); await wait(700); await key('PageDown'); await at(1, 'playing');
  const both = await until('the next song handed over early', async () => { const s = await heard(); return s.playing.length === 2 && s; }, 6000);
  assert.equal(both.playing[1].zero, both.playing[0].end, 'to the sample'); await at(2, 'playing'); step('one song ran on into the next');
  await key('Escape', 'keyDown'); await wait(1700); await key('Escape', 'keyUp'); await at(2, 'waiting'); step('held: it faded out and waits at the same song');

  await wait(600); await key('Space'); await at(2, 'playing'); await wait(1500);
  const lines = log().length; const main = app.process().pid; const real = await app.evaluate(() => process.pid);
  kill(real); if (main !== real) kill(main); const died = Date.now();
  await until('the watchdog', () => /on again at/.test(log().slice(lines)), 20000);
  const [, said] = /on again at ([\d.]+)/.exec(log().slice(lines)); step(`the whole program was killed: back after ${((Date.now() - died) / 1000).toFixed(1)} s, at ${said} s of the song`);
  const back = Date.now(); await at(3, 'waiting'); assert.ok(Date.now() - back > 2500, `it played on to its end, not ${Date.now() - back} ms`); step('and that song ended by itself');
  assert.ok(!/ERROR/.test(log()), 'nothing went wrong quietly'); console.log('PASS');
} catch (err) { console.error(err); process.exitCode = 1; } finally {
  pids = [...log().matchAll(/pid (\d+)/g)].map((m) => Number(m[1])).filter((p) => p !== process.pid);
  const { writeFileSync } = await import('node:fs'); writeFileSync(path.join(data, 'closed'), '');       // the watchdog lets it be
  if (pids.length) kill(pids.at(-1)); await app.close().catch(() => {}); if (process.exitCode) console.log(log());
  process.exit();
}
