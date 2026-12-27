// Which of the programs that run could spoil the gig, and why. `judge` is pure.

/** Known trouble: [what, why, name or maker]. The first that fits counts. */
const KNOWN = [
  ['assistant', 'An assistant: it keeps a browser of its own running, updates itself and shows messages.', /claude|chatgpt|openai|copilot|gemini|perplexity|cursor|ollama|lm ?studio/i],
  ['remote', 'Lets somebody take over the screen from outside.', /teamviewer|anydesk|rustdesk|splashtop|logmein|vncserver|winvnc|remoting_host|screenconnect|parsec/i],
  ['scanner', 'A virus scanner of its own: it can start a scan in the middle of a song.', /avast|\bavg|mcafee|norton|nortonsecurity|kaspersky|\bavp\b|bitdefender|\besets?\b|ekrn|sophos|malwarebytes|mbam|trend micro|f-secure|avira|webroot/i],
  ['sync', 'Copies files over the network by itself.', /onedrive|googledrivefs|dropbox|icloud|megasync|nextcloud|syncthing|backblaze|carbonite|\bbox\b|creative ?cloud|adobecollabsync|acronis|backup/i],
  ['updater', 'Looks for updates and installs them by itself.', /updat|autoupd|\bpatch/i],
  ['games', 'A game shop: it downloads by itself and lays things over the screen.', /steam|epicgames|battle\.net|\borigin\b|eadesktop|ubisoft|upc\.exe|galaxyclient|riot|gamebar|xboxapp|overwolf/i],
  ['messages', 'Shows messages and plays sounds.', /teams|slack|discord|whatsapp|telegram|skype|zoom|signal|messenger|outlook|\bolk\b|thunderbird|phoneexperiencehost/i],
  ['sound', 'Plays or records sound itself.', /spotify|itunes|applemusic|\bvlc|reaper|obs64|obs32|audacity|ableton|cubase|foobar|musicbee|nvidia (share|overlay|broadcast)|voicemeeter/i],
  ['browser', 'A browser: tabs keep working, and can play sound.', /chrome|msedge\.exe|firefox|brave|opera|vivaldi/i],
  ['vpn', 'A connection that keeps coming back.', /vpn|wireguard|tailscale|zerotier/i],
  ['tuning', 'A "clean-up" or lights program: these are known to disturb sound.', /ccleaner|iobit|armou?ry|asus.*(framework|optimi)|icue|razer|logi(options|_)|lghub|dragon ?center|msi ?center|nahimic|sonic ?studio|killer.*(network|service)|vantage|supportassist|hp ?(omen|support)/i],
];
/** Makers of the parts in the computer. Their helpers belong here. */
const PARTS = /realtek|intel|nvidia|advanced micro|\bamd\b|qualcomm|mediatek|synaptics|\belan\b|focusrite|steinberg|yamaha|behringer|roland|boss|presonus|motu|\brme\b|native instruments|m-audio|audient|universal audio|displaylink/i;
/** Windows' own, in words. */
const JOBS = { 'msmpeng.exe': 'The virus scanner of Windows', 'tiworker.exe': 'Windows installing updates', 'trustedinstaller.exe': 'Windows installing updates', 'mousocoreworker.exe': 'Windows looking for updates', 'searchindexer.exe': 'Windows indexing files', 'searchprotocolhost.exe': 'Windows indexing files', 'compattelrunner.exe': 'Windows collecting reports', 'wermgr.exe': 'Windows sending an error report', 'defrag.exe': 'Windows tidying the disk', 'dismhost.exe': 'Windows cleaning up', 'mscorsvw.exe': 'Windows preparing programs after an update' };

export const BUSY_CPU = 3;        // percent of the whole computer, over the whole look
export const BUSY_DISK = 5;       // MB a second, network included
/** Driver time on the busiest core, in percent. An idle computer that is fit for sound is near 0. */
export const BUSY_DRIVERS = 10;

const lower = (s) => String(s || '').toLowerCase();
const under = (p, dir) => lower(p).startsWith(`${lower(dir).replace(/\\+$/, '')}\\`);
function isWindows(p, root) {
  if (!p.path) return true;            // Windows shows the place of everything but its own protected ones
  return under(p.path, root) || /\\windows defender( advanced threat protection)?\\|\\windowsapps\\microsoft(windows)?\.(?!.*teams|.*outlook|.*skype)|\\common files\\microsoft shared\\/i.test(p.path);
}

/** `[{key, title, level, why, close}]`, the worst first. `level`: 'stop' works hard right now or is
 *  known trouble, 'look' is only not known, 'fine' was said to be fine or is part of the computer.
 *  `own`: the player's own exe. `fine`: keys somebody said are fine. */
export function judge(found, { own = '', fine = [] } = {}) {
  const groups = new Map();
  for (const p of found.processes) {
    if (own && lower(p.path) === lower(own)) continue;
    if (/^(wmiprvse|wmiapsrv)\.exe$/i.test(p.name)) continue;          // it answers this very check
    const key = lower(p.name); const g = groups.get(key) || { key, cpu: 0, disk: 0, list: [] };
    g.cpu += p.cpu; g.disk += p.disk; g.list.push(p); groups.set(key, g);
  }
  const out = [];
  for (const g of groups.values()) {
    const p = g.list.find((x) => x.path) || g.list[0]; const win = g.list.every((x) => isWindows(x, found.windows));
    const services = [...new Set(g.list.flatMap((x) => x.services))]; const words = `${p.name} ${p.about} ${p.company} ${services.join(' ')}`;
    const busy = [g.cpu >= BUSY_CPU && `${Math.round(g.cpu)} % of the processor`, g.disk >= BUSY_DISK && `${Math.round(g.disk)} MB a second`].filter(Boolean).join(' and ');
    if (win && !busy) continue;
    const known = win ? null : KNOWN.find(([, , re]) => re.test(words)); const part = !win && !known && PARTS.test(`${p.company} ${p.about}`);
    const title = JOBS[g.key] || p.about || p.name.replace(/\.exe$/i, '');
    const said = !win && fine.includes(g.key);
    const why = [busy && `Works hard right now: ${busy}.`, said ? 'You said this one is fine.' : win ? 'Part of Windows.' : known ? known[1] : part ? 'Belongs to a part of this computer.' : 'Not part of Windows. Close it, unless the gig needs it.'].filter(Boolean).join(' ');
    out.push({ key: g.key, title, maker: p.company, level: busy ? 'stop' : said || part ? 'fine' : known ? 'stop' : 'look', why, close: !win, service: services.length > 0 });
  }
  if (found.drivers >= BUSY_DRIVERS) out.push({ key: '(drivers)', title: 'A driver', maker: '', level: 'stop', why: `Drivers take ${Math.round(found.drivers)} % of one core, and sound is the first to miss it. Unplug what the gig does not need, switch Wi-Fi and Bluetooth off, and check again.`, close: false, service: false });
  for (const s of found.scanners) if (!/defender/i.test(s) && !out.some((x) => lower(x.title).includes(lower(s).split(' ')[0]))) out.push({ key: `(${lower(s)})`, title: s, maker: '', level: 'stop', why: KNOWN[1][1], close: false, service: true });
  const rank = { stop: 0, look: 1, fine: 2 };
  return out.sort((a, b) => rank[a.level] - rank[b.level] || a.title.localeCompare(b.title));
}
