// The window for before the gig: open a show, choose the sound card, the screens and the pedal, get
// Windows quiet, and start. One screen for each, picked in the menu on the left; the header with
// what is still missing and the start button is on all of them. While the show runs it is hidden.
import { h, fill } from '/shared/lib/dom.js';
import { ready } from '/lib/ready.js';
import { PAGES, badges, firstStop } from '/lib/pages.js';

const { gig } = window; let s = null; let computer = null; let error = ''; let busy = ''; let learning = false; let foot = '';
let page = null;
const body = h('main'); const head = h('header'); const nav = h('nav', { 'aria-label': 'Screens' }); document.body.append(head, nav, body);
/** To another screen, at its top. */
const go = (to) => { page = to; error = ''; draw(); body.scrollTop = 0; };

async function ask(name, data, what = '') {
  error = ''; if (what) { busy = what; draw(); }
  const got = await gig.ask(name, data); if (what) busy = '';
  if (got?.error) { error = got.error.replace(/^Error: /, ''); draw(); return null; }
  return got?.ok;
}
const set = async (change) => { const next = await ask('settings', change); if (next) { s = { ...s, ...next }; draw(); } };
const button = (text, onclick, more = {}) => h('button', { type: 'button', onclick, disabled: !!busy, ...more }, text);
const pick = (label, value, options, change, none = 'Choose') => h('label', { class: 'field' }, label,
  h('select', { onchange: (e) => change(e.target.value) }, h('option', { value: '', selected: !value }, none), options.map(([v, t]) => h('option', { value: v, selected: v === value }, t))));
/** What the folder of Google Drive said last, in one line. */
function kept({ update, settings }) {
  if (settings.freeze) return 'Kept as it is: changes on the site do not come in.';
  if (!update) return 'Looking for changes in Google Drive.';
  if (update.state === 'nodrive') return 'The Google Drive folder is not here, so changes on the site do not come in. Start Google Drive, or choose the folder below.';
  if (update.state === 'none') return 'Google Drive has no show from the site yet.';
  if (update.state === 'waiting') return `A newer show is coming. Waiting for Google Drive: ${update.missing.slice(0, 3).join(', ')}${update.missing.length > 3 ? ` and ${update.missing.length - 3} more` : ''}.`;
  return `Up to date with Google Drive, looked at ${new Date(update.at).toLocaleTimeString()}.`;
}
const holding = async (remove) => { const got = await ask('holding', remove); if (got) { s = { ...s, ...got }; draw(); } };
const clock = (t) => (t ? `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}` : '');
const db = (v) => (v ? `${v > 0 ? '+' : ''}${v} dB` : 'as it is');
const stepper = (v, change, name) => h('div', { class: 'trim' }, button('−', () => change(v - 1), { 'aria-label': `${name} quieter` }), h('span', {}, db(v)), button('+', () => change(v + 1), { 'aria-label': `${name} louder` }));
const told = (list, where) => { const mine = list.filter((x) => x.where === where); return mine.length ? h('ul', { class: 'say' }, mine.map((x) => h('li', { class: x.level }, x.text))) : null; };

function draw() {
  if (!s) return;
  const { show, settings, engine, screens } = s; const list = ready({ ...s, computer }); const stops = list.filter((x) => x.level === 'stop').length;
  const at = document.activeElement; const spot = at && at !== document.body ? [...document.querySelectorAll('button, select, input')].indexOf(at) : -1;
  page ??= show ? 'songs' : 'show';
  const first = show && firstStop(list); const counts = badges(list);
  fill(head, h('div', {}, h('h1', {}, show ? show.name : 'Ramba Player'), h('p', { class: busy ? '' : stops ? 'err' : 'good' }, busy || (show ? stops ? h('button', { type: 'button', class: 'link', onclick: () => go(first) }, `${stops} ${stops === 1 ? 'thing' : 'things'} to put right first`) : 'Ready for the gig' : 'Open the show file from the site'))),
    show ? button('Start the show', () => ask('stage', 0), { class: 'primary big' }) : button('Open a show', open, { class: 'primary big' }));
  fill(nav, PAGES.map(([id, title]) => { const c = show && counts[id]; return h('button', { type: 'button', class: 'tab', 'aria-current': id === page ? 'page' : null, onclick: () => go(id) }, h('span', {}, title),
    c ? h('span', { class: `badge ${c.level}`, 'aria-label': `${c.n} ${c.level === 'stop' ? 'to put right' : 'to look at'}` }, c.n) : null); }));
  const screen_ = { songs: () => songsPage(list), show: () => showPage(list), setup: () => setupPage(list), check: () => machine(list), player: thePlayer }[page];
  fill(body, error ? h('p', { class: 'err', role: 'alert' }, error) : null, screen_());
  if (spot >= 0) document.querySelectorAll('button, select, input')[spot]?.focus();
}
function showPage(list) {
  const { show, settings } = s;
  return h('section', { id: 'show' }, h('h2', {}, 'Shows'), told(list, 'show'),
      show ? h('p', { class: 'quiet' }, [show.venue, show.date, `${show.songs.length} songs`].filter(Boolean).join(', '), '. Changes on the site come in by themselves through Google Drive.') : h('p', { class: 'quiet' }, 'The show comes in by itself through Google Drive. Without it: on the site, Show, then "Download for the player", and open that file here.'),
      h('p', { class: s.update?.state === 'waiting' || s.update?.state === 'nodrive' ? 'bad quiet' : 'quiet' }, kept(s)),
      h('label', { class: 'tick' }, h('input', { type: 'checkbox', checked: settings.freeze, onchange: (e) => set({ freeze: e.target.checked }) }), 'Keep the show as it is (after the last rehearsal)'),
      s.update?.state === 'nodrive' ? h('div', { class: 'row' }, button('Choose the Google Drive folder', async () => { const got = await ask('driveFolder'); if (got) { s = { ...s, ...got }; draw(); } })) : null,
      h('div', { class: 'fields' }, button('Open a show', open), s.shows.length > 1 ? pick('Shows on this computer', show?.id, s.shows.map((x) => [x.id, `${x.name}, ${new Date(x.made).toLocaleString()}`]), async (id) => { const next = id && await ask('choose', id); if (next) { s = next; draw(); } }, 'An earlier show') : null));
}
function songsPage(list) {
  const { show, settings } = s;
  if (!show) return h('section', { id: 'songs' }, h('h2', {}, 'Set list'), h('p', { class: 'quiet' }, 'No show yet.'), h('div', { class: 'row' }, button('Go to Shows', () => go('show'))));
  return h('section', { id: 'songs' }, h('h2', {}, 'Set list'), told(list.filter((x) => !show.songs.some((g) => x.text.startsWith(`${g.title}: `))), 'songs'),
      h('p', { class: 'quiet' }, 'Every song gets the same loudness by itself. Use − and + for the ones that still stick out.'),
      h('ol', { class: 'songs' }, show.songs.map((g, i) => h('li', {}, h('span', { class: 'n' }, i + 1), h('b', {}, g.title), h('span', { class: 'long' }, clock(g.length)),
        g.silent ? h('span', { class: 'quiet' }, 'Nothing plays') : stepper(settings.trims[g.ref] || 0, (v) => set({ trims: { ...settings.trims, [g.ref]: Math.max(-12, Math.min(6, v)) } }), g.title),
        button('Start here', () => ask('stage', i), { 'aria-label': `Start the show at ${g.title}` }), g.problems.length ? h('p', { class: 'bad quiet' }, g.problems.join(' ')) : null))));
}
function setupPage(list) {
  const { settings, engine, screens } = s;
  return [h('section', {}, h('h2', {}, 'Sound'), told(list, 'sound'),
      h('div', { class: 'fields' }, pick('Sound card to the PA', settings.sound && (engine.cards || []).find((c) => c.label === settings.sound.label)?.id, (engine.cards || []).map((c) => [c.id, c.label]), (id) => { const c = engine.cards.find((x) => x.id === id); set({ sound: c ? { id: c.id, label: c.label } : null }); }),
        h('label', { class: 'field' }, 'Count-in volume', stepper(settings.count, (v) => set({ count: Math.max(-24, Math.min(12, v)) }), 'Count-in')), button('Test left, right, both', () => gig.send('engine', { name: 'beep' })))),
    h('section', {}, h('h2', {}, 'Screens'), told(list, 'screens'),
      h('div', { class: 'fields' }, ['prompter', 'wall'].map((r) => pick(r === 'wall' ? 'LED wall' : 'Teleprompter', String(screens.now[r]?.id ?? ''), screens.list.map((d, i) => [String(d.id), `${i + 1}: ${d.label || 'Screen'} ${d.width} × ${d.height}`]), (id) => { const other = r === 'wall' ? 'prompter' : 'wall'; const d = screens.list.find((x) => String(x.id) === id) || null; const next = { ...settings.screens, [r]: d }; if (d && next[other]?.id === d.id) next[other] = null; set({ screens: next }); }, 'None')), button('Show the numbers on the screens', () => ask('which'))),
      h('div', { class: 'row' }, button(settings.holding ? 'Choose another holding picture or film' : 'Choose a holding picture or film', () => holding()), settings.holding ? [h('span', { class: 'quiet' }, settings.holding.name), button('Remove', () => holding(true))] : null),
      h('p', { class: 'quiet' }, 'Shown on the LED wall from “Start the show” until the first song. Without one the wall shows the title of the first song.'),
      h('div', { class: 'fields' }, pick('Teleprompter letters', String(settings.size), ['Smallest', 'Small', 'Normal', 'Big', 'Bigger', 'Biggest'].map((t, i) => [String(i), t]), (v) => set({ size: Number(v || 2) })),
        pick('LED wall behind the sound?', String(settings.wallDelay), [0, -40, -80, -120, -160, -200].map((v) => [String(v), v ? `Pictures ${-v} ms earlier` : 'No, together']), (v) => set({ wallDelay: Number(v || 0) })))),
    h('section', {}, h('h2', {}, 'Pedal'), told(list, 'pedal'),
      h('div', { class: 'fields' }, pick('Pedal that changes its sounds', settings.pedalOut, (engine.outs || []).map((n) => [n, n]), (n) => set({ pedalOut: n }), 'None')),
      h('div', { class: 'row' }, button(learning ? 'Now press the footswitch once' : settings.foot ? 'Learn another footswitch' : 'Learn the footswitch', () => { learning = true; gig.send('engine', { name: 'learn' }); draw(); }), settings.foot ? h('span', { class: 'good' }, foot || 'Press it to try it') : null),
      h('p', { class: 'quiet' }, 'A tap starts the song. Held for a second and a half, it stops a song that plays, or goes back to the song before. A tap while a song plays does nothing, so nobody stops the band by accident.'))];
}
const checkIt = async () => { go('check'); const got = await ask('check', null, 'Checking'); if (got) s = { ...s, ...got }; await look(); };
/** One line of the check, whatever it is about. */
const said = (level, title, text, more) => h('li', { class: level }, h('span', { class: 'dot' }), h('div', {}, h('b', {}, title), text ? h('p', { class: 'quiet' }, text) : null, more));
function machine(list) {
  const { settings, checks, programs, facts } = s; const extra = list.filter((x) => x.where === 'computer' && !(checks || []).some((c) => x.text.startsWith(c.title)));
  const quit = async (all) => { const got = await ask('close', all.map((p) => p.key), all.length === 1 ? `Quitting ${all[0].title}` : 'Quitting them all'); if (got) { s = { ...s, ...got }; if (got.left.length) error = `Still open: ${got.left.join(', ')}. It may be asking something in its own window, or it starts again by itself: then remove it in the settings of Windows, under Apps.`; draw(); } };
  const set_ = (checks || []).map((c) => ({ level: c.ok || (c.id === 'network' && settings.keepNetwork) ? 'ok' : ['sleep', 'updates', 'restart', 'notifications', 'screensaver', 'network'].includes(c.id) ? 'stop' : 'look', title: c.ok ? c.title : `${c.title}: not yet`, text: c.ok ? c.text : c.detail || c.text }));
  const rank = { stop: 0, look: 1, ok: 2 }; const near = facts ? list.filter((x) => x.where === 'screens' || x.where === 'show' || /battery/.test(x.text)).map((x) => ({ level: x.level, title: x.text, text: '' })) : [];
  const lines = [...near, ...(facts || []), ...set_].sort((x, y) => rank[x.level] - rank[y.level]); const right = lines.filter((l) => l.level === 'ok');
  const others = (programs || []).filter((p) => p.level !== 'fine'); const fine = (programs || []).filter((p) => p.level === 'fine'); const open_ = others.filter((p) => p.close);
  const one = (p) => said(p.level === 'fine' ? 'ok' : p.level, p.title, p.why, p.level !== 'fine' && p.close ? h('div', { class: 'row' }, button('Quit it', () => quit([p]), { 'aria-label': `Quit ${p.title}` }), settings.fine.includes(p.key) ? null : button('This one is fine', () => set({ fine: [...settings.fine, p.key] }), { 'aria-label': `${p.title} is fine` })) : null);
  const stops = lines.filter((l) => l.level === 'stop').length + others.filter((p) => p.level === 'stop').length; const looks = lines.filter((l) => l.level === 'look').length + others.filter((p) => p.level === 'look').length;
  return h('section', { id: 'check' }, h('h2', {}, 'Gig check'), told(extra, 'computer'),
    h('p', { class: 'quiet' }, 'For the gig, not needed to try things out. The check takes a minute or two and changes nothing. It compares the files with Google Drive, tries the sound card for gaps, sends the patch changes to the pedal, and looks at Windows, the memory, the disk and every program that runs.'),
    h('div', { class: 'row' }, button('Run the prerequisites check', checkIt, { class: 'primary' }), s.show?.drive ? button('Choose the Google Drive folder', async () => { const got = await ask('driveFolder'); if (got) { s = { ...s, ...got }; draw(); if (s.facts) checkIt(); } }) : null),
    facts ? h('p', { class: stops ? 'err' : 'good' }, stops ? `Not ready: ${stops} to put right${looks ? `, ${looks} to look at` : ''}` : looks ? `Nothing in the way, ${looks} to look at` : 'Ready for the gig') : null,
    facts ? h('ul', { class: 'checks' }, lines.filter((l) => l.level !== 'ok').map((l) => said(l.level, l.title, l.text))) : null,
    others.length ? h('h2', {}, 'Programs that could disturb') : null, open_.length > 1 ? h('div', { class: 'row' }, button(`Quit all ${open_.length}`, () => quit(open_))) : null,
    others.length ? h('ul', { class: 'checks' }, others.map(one)) : null,
    right.length || fine.length ? h('details', {}, h('summary', {}, `${right.length + fine.length} ${right.length + fine.length === 1 ? 'thing is' : 'things are'} right`), h('ul', { class: 'checks' }, right.map((l) => said('ok', l.title, l.text)), fine.map(one)), settings.fine.length ? button('Forget what I said is fine', () => set({ fine: [] })) : null) : null,
    h('h2', {}, 'Quiet Windows'),
    h('p', { class: 'quiet' }, 'Turns off sleep, updates, indexing, scans, notifications, the sounds of Windows, Wi-Fi and Bluetooth, and quits assistants, chats and file copiers. How everything was is written down first, so it can all be put back.'),
    h('div', { class: 'row' }, button('Get it ready for the gig', async () => { await mode('On', 'Getting Windows ready. Say yes to its question.'); if (s.facts) checkIt(); }), computer?.saved ? button('Put everything back', () => mode('Off', 'Putting everything back. Say yes to the question of Windows.')) : null),
    h('label', { class: 'tick' }, h('input', { type: 'checkbox', checked: settings.keepNetwork, onchange: (e) => set({ keepNetwork: e.target.checked }) }), 'Leave the network and Bluetooth on'),
    h('label', { class: 'tick' }, h('input', { type: 'checkbox', checked: settings.autostart, onchange: (e) => set({ autostart: e.target.checked }) }), 'Go straight to the show when this computer starts'),
    h('h2', {}, 'By hand, once'), h('ul', { class: 'checks' }, [
      ['A UPS between the wall and this computer', 'A power cut is the one thing no program can help with. Put the sound card and the teleprompter on it too.'],
      ['In the BIOS: switch on after a power cut', 'Usually called "Restore on AC power loss". With "Go straight to the show" and signing in without a password, the show comes back by itself.'],
      ['Every cable fixed with tape', 'USB, HDMI and power, at both ends.'],
      ['The show on a second computer', 'The same file on any Windows laptop is the spare.'],
    ].map(([a, b]) => h('li', { class: 'hand' }, h('span', { class: 'dot' }), h('div', {}, h('b', {}, a), h('p', { class: 'quiet' }, b))))));
}
/** The program itself. It goes online for this and nothing else, and only from here. */
function thePlayer() {
  const { version, newest } = s; const find = async () => { const got = await ask('lookForPlayer', null, 'Asking the site'); if (got) s = { ...s, ...got }; draw(); };
  return h('section', { id: 'player' }, h('h2', {}, 'Player'),
    h('p', { class: 'quiet' }, `Version ${version}. It never changes by itself. Take a new version at home, not on the day of the gig, and on the spare computer too.`),
    newest ? h('p', { class: newest.newer ? '' : 'good' }, newest.newer ? `Version ${newest.version} is there, ${Math.round(newest.bytes / 1e6)} MB. Your shows and settings stay.` : 'This is the newest version.') : null,
    h('div', { class: 'row' }, newest?.newer ? button(`Install version ${newest.version}`, () => ask('installPlayer', null, 'Downloading'), { class: 'primary' }) : button('Look for a new version', find)));
}
async function mode(what, text) { const got = await ask('gigmode', what, text); if (got) s = { ...s, ...got }; await look(); }
async function look() { computer = await ask('computer') ?? computer; draw(); }
async function open(file) { const next = await ask('open', typeof file === 'string' ? file : null, 'Copying the show to this computer'); if (next) { s = next; page = 'songs'; body.scrollTop = 0; } draw(); }

gig.on((name, data) => {
  if (!s) return;
  if (name === 'view') { s = { ...s, ...data }; draw(); }
  if (name === 'engine') {
    const { learned, foot: f } = data;
    if (learning && learned && learned.n !== s.engine.learned?.n) { learning = false; if (!learned.none) set({ foot: { key: learned.key, release: learned.release }, pedalIn: learned.name }); else error = 'Nothing came from the footswitch. Is the pedal on and connected by USB?'; }
    if (f && f.n !== s.engine.foot?.n) foot = f.gesture === 'hold' ? 'Held' : 'Tapped';
    s = { ...s, engine: data }; draw();
  }
  if (name === 'screens') { s = { ...s, screens: data }; draw(); }
  if (name === 'damaged') { s = { ...s, damaged: data }; draw(); }
  if (name === 'opened') { s = data; busy = ''; draw(); } if (name === 'failed') { error = data; busy = ''; draw(); }
  if (name === 'updating') { head.querySelector('p').textContent = `Taking in the newer show from Google Drive: ${data[0]} of ${data[1]}`; }
  if (name === 'step') { busy = data; head.querySelector('p').textContent = busy; }
  if (name === 'taking') { busy = `Copying the show to this computer: ${Math.round(data * 100)} %`; head.querySelector('p').textContent = busy; }
});
addEventListener('dragover', (e) => { e.preventDefault(); document.body.classList.add('over'); });
addEventListener('dragleave', (e) => { if (!e.relatedTarget) document.body.classList.remove('over'); });
addEventListener('drop', (e) => { e.preventDefault(); document.body.classList.remove('over'); const f = e.dataTransfer.files[0]; if (f) open(gig.pathOf(f)); });
s = await ask('start'); await look(); setInterval(look, 30_000); gig.send('ready');
if (s.checkNow) checkIt();
