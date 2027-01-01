// The sound. It gets a whole song in memory and hands it to the sound card in one go, so nothing
// else on this computer can make it stop: not the pictures, not the program around it. The pedal
// lives here too, because this is where the time is.
import { PEDAL_LEAD, soundAt } from '/lib/clock.js';
import { footswitch, learn, meaning } from '/lib/footswitch.js';
import { gains } from '/lib/loudness.js';
import { change, isGx100, memory, number, select, where, WHERE, WHO } from '/lib/pedal.js';

const { gig } = window;
const RATE = 48000; const FADE = 1.6;
const db = (v) => 10 ** (v / 20);
let ctx = null; let songs = []; let id = ''; let settings = {}; let index = 0; let phase = 'waiting';
let playing = [];             // [{index, song, zero, end, sources, gain}]: `zero` is the show's 0 on ctx's clock
let buffers = new Map(); let moved = { time: 0, at: 0 }; let lost = null;

// ── the sound card ───────────────────────────────────────────────────────
function open() {
  const old = ctx; ctx = new AudioContext({ latencyHint: 'playback', sampleRate: RATE }); old?.close().catch(() => {});
  // Something always runs, silently: a card that falls asleep swallows the first click.
  const quiet = ctx.createConstantSource(); const none = ctx.createGain(); none.gain.value = 0; quiet.connect(none).connect(ctx.destination); quiet.start();
  ctx.resume().catch(() => {}); moved = { time: ctx.currentTime, at: performance.now() };
  return card();
}
/** Go to the chosen sound card. Without it there is still sound, on whatever Windows uses. */
async function card() {
  const all = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audiooutput');
  const real = all.filter((d) => d.deviceId !== 'default' && d.deviceId !== 'communications');
  const usual = all.find((d) => d.deviceId === 'default');
  const mine = settings.sound && (real.find((d) => d.deviceId === settings.sound.id) || real.find((d) => d.label === settings.sound.label));
  try {
    if (ctx.sinkId !== (mine?.deviceId || '')) { await ctx.setSinkId(mine?.deviceId || ''); gig.send('log', `on ${mine?.label || 'the usual sound card'}`); }
    if (ctx.state !== 'running') await ctx.resume();
  } catch (err) { gig.send('log', `the sound card did not open: ${err.message}`); }
  lost = settings.sound && !mine ? `The sound card is gone (${settings.sound.label})` : null;
  gig.send('alarm', { id: 'sound', text: lost });
  gig.send('says', { cards: real.map((d) => ({ id: d.deviceId, label: d.label })), card: mine?.label || null, usual: usual?.label?.replace(/^\S+ - /, '') || '', rate: ctx.sampleRate });
}
let turn = 0; navigator.mediaDevices.addEventListener('devicechange', () => { clearTimeout(turn); turn = setTimeout(card, 500); });

// ── a song in memory ─────────────────────────────────────────────────────
function load(i) {
  const song = songs[i]; if (!song || song.silent) return Promise.resolve(null);
  if (!buffers.has(i)) {
    const one = async (f) => { if (!f) return null; const r = await fetch(`show://${id}/${f.path}`); if (!r.ok) throw new Error(`${f.path} is not there`); return { at: f.at || 0, sound: await ctx.decodeAudioData(await r.arrayBuffer()) }; };
    const job = Promise.all([one(song.files.count), one(song.files.backing)]).then((l) => l.filter(Boolean));
    job.catch((err) => { buffers.delete(i); gig.send('log', `${song.title}: ${err.message}`); gig.send('alarm', { id: 'file', text: `${song.title} cannot be read` }); });
    buffers.set(i, job);
  }
  return buffers.get(i);
}
function keep(i) {            // this one, the one before (to play it again) and the next
  for (const k of buffers.keys()) if (Math.abs(k - i) > 1) buffers.delete(k);
  load(i).then(() => load(i + 1)).then(() => load(i - 1)).catch(() => {});
}
const lasts = (parts, song) => Math.max(song.count_in, ...parts.map((p) => p.at + p.sound.duration));

// ── playing ──────────────────────────────────────────────────────────────
function schedule(i, parts, zero, from) {
  const song = songs[i]; const gain = ctx.createGain(); gain.gain.value = db(song.gain || 0); gain.connect(ctx.destination);
  const sources = parts.map((p) => {
    const s = ctx.createBufferSource(); s.buffer = p.sound; const start = p.at - from;
    let to = gain;
    if (p.sound === parts[0].sound && parts.length > 1) { to = ctx.createGain(); to.gain.value = db(settings.count || 0); to.connect(gain); }   // the count-in has a level of its own
    s.connect(to);
    if (start >= 0) s.start(zero + p.at); else if (-start < p.sound.duration) s.start(zero + from, -start);
    return s;
  });
  playing.push({ index: i, song, zero, end: zero + lasts(parts, song), sources, gain, next: false });
}
let asked = 0;
async function play({ index: i, at = 0 }) {
  const mine = ++asked; const since = performance.now(); index = i; phase = 'playing';
  let parts; try { parts = await load(i); } catch { parts = null; }
  if (mine !== asked) return;
  if (!songs[i] || songs[i].silent) { report(); return; }
  if (!parts) { phase = 'waiting'; gig.send('ended'); return; }
  silence();
  if (ctx.state !== 'running') await ctx.resume().catch(() => {});
  // Coming back into a running song: the time the loading took has passed for the band too.
  const from = at ? at + (performance.now() - since) / 1000 + 0.08 + late() : 0;
  schedule(i, parts, ctx.currentTime + 0.08 - from, from);
  sent = null; keep(i); report();
}
function silence() { for (const p of playing) { for (const s of p.sources) try { s.stop(); } catch { /* it never started */ } p.gain.disconnect(); } playing = []; }
function stop() {
  asked += 1; phase = 'stopping'; const now = ctx.currentTime;
  for (const p of playing) { p.gain.gain.cancelScheduledValues(now); p.gain.gain.setValueAtTime(p.gain.gain.value, now); p.gain.gain.linearRampToValueAtTime(0, now + FADE); p.end = Math.min(p.end, now + FADE + 0.05); p.last = true; }
  if (!playing.length) { phase = 'waiting'; gig.send('ended'); }
}
const late = () => ctx.outputLatency || ctx.baseLatency || 0;      // what is heard now left here a moment ago

let sent = null; let changes = 0; let deaf = false;
function pedal(song, t) {
  if (!song) return;
  const now = soundAt(song, t + PEDAL_LEAD); const key = now && `${song.ref} ${now.at}`;
  if (!now || key === sent) return;
  const n = number(now.memory);
  if (n === null) { sent = key; gig.send('log', `${now.memory} is not a memory of the pedal: change it by foot`); return; }
  if (!out) return;
  sent = key; const mine = ++changes; const to = out;
  // The first message leaves at once; asking whether it arrived is done beside the show.
  change(n, { send: (b) => to.send(b), ask: () => talk(WHERE, where), wait, current: () => mine === changes }).then((went) => {
    if (went === null) return;
    gig.send('alarm', { id: 'pedalSound', text: went === 'wrong' ? `The pedal did not change to ${now.name || now.memory}` : null });
    if (went === 'unheard' && !deaf) gig.send('log', 'the pedal does not answer, so its changes cannot be checked');
    deaf = went === 'unheard';
  }).catch((err) => { if (mine === changes) sent = null; gig.send('log', `the pedal did not take it: ${err.message}`); });
  gig.send('says', { pedalSent: now.name || now.memory });
}

function report() {
  if (phase === 'playing' && !playing.length && !songs[index]?.silent) return;      // still loading: the screens go on by themselves
  const now = ctx.currentTime - late();
  const p = playing.findLast((x) => x.zero <= now) || playing[0];
  gig.send('clock', p ? { index: p.index, at: now - p.zero, running: true } : { index, at: 0, running: false });
}
setInterval(() => {
  const now = ctx?.currentTime ?? 0; const wall = performance.now(); if (!ctx) return;
  // ── is the card still taking sound? ──
  if (now !== moved.time) moved = { time: now, at: wall };
  else if (wall - moved.at > 1500) {
    const p = playing.findLast((x) => x.zero <= now) || playing[0]; const at = p ? now - late() - p.zero + (wall - moved.at) / 1000 : null;
    gig.send('log', `the sound card stood still (${ctx.state}); opening it again`); moved = { time: now, at: wall }; playing = [];
    open().then(() => { if (p && at < p.end - p.zero && phase === 'playing') play({ index: p.index, at }); else if (p) { phase = 'waiting'; gig.send('ended'); } });
    return;
  }
  const p = playing.findLast((x) => x.zero <= now);
  if (p) {
    pedal(p.song, now - p.zero);
    // Straight on into the next one: handed over early, to start on the very sample this one ends.
    if (p.song.run_on && !p.next && !p.last && songs[p.index + 1] && !songs[p.index + 1].silent && p.end - now < 20) {
      p.next = true; load(p.index + 1).then((parts) => { if (playing.includes(p) && !p.last && parts) schedule(p.index + 1, parts, Math.max(p.end, ctx.currentTime + 0.02), 0); });
    }
    if (now - late() >= p.end) {
      playing = playing.filter((x) => x !== p); p.gain.disconnect();
      if (playing.length) { index = playing[0].index; keep(index); } else { phase = 'waiting'; report(); gig.send('ended'); }
    }
  }
}, 25);
setInterval(() => { if (ctx) report(); }, 100);

// ── the pedal ────────────────────────────────────────────────────────────
let midi = null; let out = null; let foot = footswitch(null); let learning = null;
async function pedals() {
  if (!midi) {
    try { midi = await navigator.requestMIDIAccess({ sysex: true }); midi.onstatechange = () => { clearTimeout(pedals.turn); pedals.turn = setTimeout(pedals, 300); }; } catch (err) { gig.send('says', { midi: false }); gig.send('log', `no MIDI: ${err.message}`); return; }
  }
  const there = (list) => [...list.values()].filter((p) => p.state === 'connected');
  const outs = there(midi.outputs); const ins = there(midi.inputs); const before = out;
  out = outs.find((p) => p.name === settings.pedalOut) || null; if (out !== before) sent = null;
  for (const i of midi.inputs.values()) i.onmidimessage = null;
  const input = ins.find((p) => p.name === settings.pedalIn);
  for (const i of learning ? ins : input ? [input] : []) i.onmidimessage = (e) => message([...e.data], i.name);
  gig.send('says', { midi: true, outs: outs.map((p) => p.name), ins: ins.map((p) => p.name) });
  const gone = [settings.pedalOut && !out, settings.pedalIn && !input];
  gig.send('alarm', { id: 'pedal', text: gone.some(Boolean) ? 'The pedal is not connected' : null });
  if (out && !playing.length) pedal(songs[index], 0);
}
function gesture(g) { const what = g && meaning(g, phase); if (g) { gig.send('says', { foot: { gesture: g, n: (gesture.n = (gesture.n || 0) + 1) } }); gig.send('gesture', what); } }
function message(bytes, name) {
  if (bytes[0] >= 0xf0) return;
  if (learning) {
    learning.list.push({ bytes, at: performance.now(), name }); clearTimeout(learning.timer);
    learning.timer = setTimeout(() => {
      const got = learn(learning.list); if (!got) return;
      const from = learning.list.find((m) => m.bytes)?.name; learning = null; gig.send('says', { learned: { ...got, name: from, n: Date.now() } });
    }, 1200);
    return;
  }
  gesture(foot.feed(bytes, performance.now()));
}
setInterval(() => gesture(foot.tick(performance.now())), 40);

// ── how loud every song is, once per show, away from the sound itself ────
let measuring = 0;
async function measureAll() {
  const mine = ++measuring; const mine_ = id; const list = songs; const found = [];
  if (list.every((s) => s.silent || s.length)) { gig.send('says', { measuring: null }); return; }
  const worker = new Worker('/levels.js', { type: 'module' });
  for (const [i, song] of list.entries()) {
    gig.send('says', { measuring: [i + 1, list.length] });
    if (song.silent) { found.push(null); continue; }
    try {
      const parts = await (async () => { const f = song.files.backing; const r = await fetch(`show://${mine_}/${f.path}`); const sound = await new OfflineAudioContext(2, 1, RATE).decodeAudioData(await r.arrayBuffer()); return { at: f.at || 0, sound }; })();
      if (mine !== measuring) { worker.terminate(); return; }
      const channels = Array.from({ length: Math.min(2, parts.sound.numberOfChannels) }, (_, c) => parts.sound.getChannelData(c).slice());
      if (channels.length === 1) channels.push(channels[0].slice());         // one channel comes out of both sides
      const m = await new Promise((done, fail) => { worker.onmessage = (e) => done(e.data); worker.onerror = () => fail(new Error('measuring')); worker.postMessage({ channels, rate: RATE }, channels.map((c) => c.buffer)); });
      found.push({ ...m, seconds: parts.at + parts.sound.duration });
    } catch (err) { gig.send('log', `${song.title} cannot be measured: ${err.message}`); found.push(null); }
  }
  worker.terminate(); if (mine !== measuring) return;
  const g = gains(found);
  gig.send('levels', { id: mine_, levels: Object.fromEntries(list.map((s, i) => [s.ref, found[i] && { gain: g[i], seconds: found[i].seconds, lufs: found[i].lufs }]).filter(([, v]) => v)) });
  gig.send('says', { measuring: null });
}

// ── trying things out ────────────────────────────────────────────────────
function beep() {
  const t = ctx.currentTime + 0.1;
  [[-1, 0], [1, 0.8], [0, 1.6]].forEach(([side, when]) => {
    const o = ctx.createOscillator(); const g = ctx.createGain(); const p = ctx.createStereoPanner(); p.pan.value = side; o.frequency.value = side ? 440 : 660;
    g.gain.setValueAtTime(0, t + when); g.gain.linearRampToValueAtTime(0.25, t + when + 0.02); g.gain.setValueAtTime(0.25, t + when + 0.5); g.gain.linearRampToValueAtTime(0, t + when + 0.6);
    o.connect(g).connect(p).connect(ctx.destination); o.start(t + when); o.stop(t + when + 0.7);
  });
}

// ── the prerequisites check: the real card and the real pedal, silently ──
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
/** Send, and wait for the first answer `read` understands; null when none comes. */
async function talk(bytes, read) {
  const ins = [...midi.inputs.values()].filter((p) => p.state === 'connected'); let hear_;
  const answer = new Promise((done) => { hear_ = (e) => { const got = read([...e.data]); if (got !== null && got !== false) done(got); }; });
  await Promise.all(ins.map((p) => p.open().catch(() => {}))); ins.forEach((p) => p.addEventListener('midimessage', hear_));
  try { out.send(bytes); } catch { /* no answer then */ }
  const got = await Promise.race([answer, wait(1200).then(() => null)]); ins.forEach((p) => p.removeEventListener('midimessage', hear_)); return got;
}
async function tryPedal() {
  const said = { there: !!out, who: false, changes: [], last: '' }; if (!out) return said;
  said.who = !!await talk(WHO, isGx100);
  // Up to four sounds of the show, never the same twice in a row; the first one at the end again.
  changes += 1;        // a change still being checked must not answer into this
  const all = songs.flatMap((s) => s.pedal || []); const list = all.filter((p, i) => all.findIndex((x) => x.memory === p.memory) === i).slice(0, 4);
  if (list.length > 1) list.push(list[0]);
  for (const p of list) {
    const n = number(p.memory); if (n !== null) out.send(select(n));
    await wait(700); const at = said.who && n !== null ? await talk(WHERE, where) : null;
    said.changes.push({ want: p.memory, got: at === null ? null : memory(at) }); said.last = p.memory;
  }
  sent = null; if (!playing.length) pedal(songs[index], 0); return said;
}
/** Twelve seconds of sound nobody hears, with the worst this program can do to itself meanwhile. */
async function trySound() {
  const stats = () => { const s = ctx.playbackStats; return s ? { events: s.underrunEvents, lost: s.underrunDuration } : null; };
  const song = songs.findIndex((s) => !s.silent && s.files.backing); const before = stats(); const from = ctx.currentTime; const start = performance.now(); let stood = false; let last = from;
  const mute = ctx.createGain(); mute.gain.value = 0; mute.connect(ctx.destination); const sources = [];
  while (performance.now() - start < 12_000) {
    if (song >= 0) {      // a whole song read and decoded again and again, as before every song
      const f = songs[song].files.backing;
      try { const r = await fetch(`show://${id}/${f.path}`); const s = ctx.createBufferSource(); s.buffer = await ctx.decodeAudioData(await r.arrayBuffer()); s.connect(mute); s.start(); sources.push(s); if (sources.length > 2) sources.shift().stop(); } catch { /* the show section says so */ }
    }
    let waste = []; for (let i = 0; i < 200_000; i += 1) waste.push({ i, s: `x${i}` }); waste = null;      // for the garbage collector
    await wait(150); if (ctx.currentTime === last) stood = true; last = ctx.currentTime;
  }
  await wait(1200); for (const s of sources) s.stop(); mute.disconnect(); const after = stats();
  return { seconds: Math.round((performance.now() - start) / 1000), gaps: before && after ? after.events - before.events : null, lost: before && after ? after.lost - before.lost : 0, stood };
}
async function prerequisites() {
  await card(); await pedals(); const all = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audiooutput');
  const sound = await trySound(); const mine = all.find((d) => d.deviceId === ctx.sinkId && d.deviceId);
  const input = midi && [...midi.inputs.values()].some((p) => p.state === 'connected' && p.name === settings.pedalIn);
  gig.send('tried', { ...sound, card: mine?.label || null, usual: all.find((d) => d.deviceId === 'default')?.label?.replace(/^\S+ - /, '') || '', channels: ctx.destination.maxChannelCount, latency: late(), wants: songs.some((s) => s.pedal?.length), pedal: await tryPedal(), input: !!input, taps: gesture.n || 0 });
}
// Gaps while the band plays go into the diary: the only honest answer to "was that us?"
let gapsBefore = 0;
setInterval(() => { const n = ctx?.playbackStats?.underrunEvents || 0; if (n > gapsBefore && playing.length) gig.send('log', `${n - gapsBefore} gaps at ${(ctx.currentTime - playing[0].zero).toFixed(1)} s of ${playing[0].song.title}`); gapsBefore = n; }, 1000);

function take(v) { songs = v.show?.songs || []; settings = v.settings; }
const hear = {
  show(v) { const same = id === (v.show?.id || ''); take(v); id = v.show?.id || ''; index = v.index; if (!same) { buffers = new Map(); measureAll(); } foot = footswitch(settings.foot); card(); pedals(); keep(index); },
  settings(v) { take(v); foot = footswitch(settings.foot); card(); pedals(); for (const p of playing) p.gain.gain.setTargetAtTime(db(songs[p.index].gain || 0), ctx.currentTime, 0.05); },
  view(v) { if (v.show?.id === id) take(v); },
  select(d) { asked += 1; index = d.index; phase = 'waiting'; if (!playing.some((p) => p.last)) silence(); sent = null; keep(index); pedal(songs[index], 0); report(); },
  play, stop, beep, prerequisites: () => { if (!playing.length) prerequisites().catch((err) => { gig.send('log', `prerequisites: ${err.message}`); gig.send('tried', null); }); },
  learn() { learning = { list: [] }; pedals(); setTimeout(() => { if (learning) { learning = null; pedals(); gig.send('says', { learned: { none: true, n: Date.now() } }); } }, 15_000); },
};
gig.on((name, data) => hear[name]?.(data));
// Only the tests listen here: a piece of the sound itself, to see that nothing is missing in it.
window.taste = () => ({ ctx, playing, index, phase });
open().then(() => gig.send('ready'));
