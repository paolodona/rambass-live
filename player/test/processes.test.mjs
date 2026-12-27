import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { judge } from '../lib/processes.js';
import { machine } from '../lib/facts.js';

const p = (name, more = {}) => ({ pid: 1, name, path: `C:\\Program Files\\X\\${name}`, company: '', about: '', window: false, services: [], cpu: 0, disk: 0, memory: 10, ...more });
const found = (...processes) => ({ seconds: 15, windows: 'C:\\Windows', scanners: ['Windows Defender'], drivers: 0.4, processes });
const win = (name, more) => p(name, { path: `C:\\Windows\\System32\\${name}`, ...more });

test('a quiet Windows has nothing to say', () => assert.deepEqual(judge(found(win('svchost.exe'), p('Registry', { path: '' }))), []));
test('a part of Windows is only named while it works hard', () => {
  const [x] = judge(found(p('MsMpEng.exe', { path: '', cpu: 22 })));
  assert.equal(x.title, 'The virus scanner of Windows'); assert.equal(x.level, 'stop'); assert.match(x.why, /22 % of the processor/); assert.equal(x.close, false);
});
test('known trouble, unknown programs, and the helpers of the parts are told apart', () => {
  const got = judge(found(p('TeamViewer_Service.exe', { about: 'TeamViewer', services: ['TeamViewer'] }), p('weird.exe'), p('RtkAudUService64.exe', { about: 'Realtek HD Audio Universal Service', company: 'Realtek Semiconductor' })));
  assert.deepEqual(got.map((x) => [x.key, x.level]), [['teamviewer_service.exe', 'stop'], ['weird.exe', 'look'], ['rtkauduservice64.exe', 'fine']]);
});
test('many small ones of one program count together', () => assert.equal(judge(found(p('a.exe', { cpu: 2 }), p('a.exe', { cpu: 2 }))).length, 1));
test('what somebody said is fine stays quiet, until it works hard', () => {
  assert.equal(judge(found(p('weird.exe')), { fine: ['weird.exe'] })[0].level, 'fine');
  assert.equal(judge(found(p('weird.exe', { cpu: 9 })), { fine: ['weird.exe'] })[0].level, 'stop');
});
test('assistants count as trouble, and the part of Windows that answers the check does not', () => {
  const got = judge(found(p('Claude.exe'), p('ChatGPT.exe'), p('ms-teams.exe'), win('WmiPrvSE.exe', { cpu: 30 })));
  assert.deepEqual(got.map((x) => [x.key, x.level]).sort(), [['chatgpt.exe', 'stop'], ['claude.exe', 'stop'], ['ms-teams.exe', 'stop']]);
});
test('the player itself is not trouble', () => assert.deepEqual(judge(found(p('Ramba Player.exe', { cpu: 40 })), { own: 'c:\\program files\\x\\ramba player.exe' }), []));
test('drivers that take too long are named, and so is another virus scanner', () => {
  const got = judge({ ...found(), drivers: 18, scanners: ['Windows Defender', 'Norton 360'] });
  assert.deepEqual(got.map((x) => x.title).sort(), ['A driver', 'Norton 360']);
});

test('on a real Windows it finds a program that hogs the processor', { skip: process.platform !== 'win32' && 'needs Windows', timeout: 90_000 }, () => {
  const hog = spawn(process.execPath, ['-e', 'for(;;);']);
  try {
    const out = path.join(mkdtempSync(path.join(os.tmpdir(), 'look at it ')), 'p.json');
    execFileSync('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', path.resolve(import.meta.dirname, '..', 'windows', 'processes.ps1'), '-Out', out, '-Seconds', '4']);
    const got = JSON.parse(readFileSync(out, 'utf8')); const said = judge(got);
    console.log('FOUND', got.processes.length, 'drivers', got.drivers, 'scanners', got.scanners, JSON.stringify(said.map((x) => [x.key, x.level, x.why])));
    console.log('FACTS', JSON.stringify(got.facts)); console.log('SAID', JSON.stringify(machine(got.facts).map((l) => [l.level, l.title, l.text])));
    assert.ok(got.facts.freeMemory > 100 && got.facts.days >= 0 && Array.isArray(got.facts.startup));
    assert.ok(got.processes.length > 20); assert.equal(said.find((x) => x.key === 'node.exe').level, 'stop'); assert.match(said.find((x) => x.key === 'node.exe').why, /processor/);
    assert.ok(!said.some((x) => x.key === 'svchost.exe' && x.close), 'nothing of Windows can be closed from here');
  } finally { hog.kill(); }
});
