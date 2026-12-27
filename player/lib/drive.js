// Does the folder Google Drive syncs to this computer hold what the show was made from? Read only.
// The site wrote into the show where Drive keeps every file, and its checksum. Reading a file whole
// is the only proof that it is really here: Drive shows files that are still in the cloud as well.
import { readdir, stat } from 'node:fs/promises';
import path from 'node:path';
import { safe, sha256 } from './library.js';

const NAME = 'Rambass Live';
const isRoot = (dir) => stat(path.join(dir, 'Songs')).then((s) => s.isDirectory(), () => false);

/** The folder a person chose, be it Rambass Live or the one around it; null when it is neither. */
export async function root(dir) {
  for (const d of dir ? [dir, path.join(dir, NAME)] : []) if (await isRoot(d)) return d;
  return null;
}
/** Where Drive for desktop puts it by itself, in English and in Italian. */
export function usual(home, letters = 'GHIJKLMNOPQRSTUVWXYZDEF') {
  const mine = ['My Drive', 'Il mio Drive'];
  return [...mine.map((m) => path.join(home, m)), ...(process.platform === 'win32' ? [...letters].flatMap((l) => mine.map((m) => `${l}:\\${m}`)) : [])];
}
export async function find(chosen, home) {
  const got = await root(chosen); if (got) return got;
  for (const d of usual(home)) { const r = await root(d); if (r) return r; }
  return null;
}

/** Every file called one of `names`, as `{name: [places]}`. */
async function elsewhere(dir, names) {
  const out = {}; const todo = [''];
  for (let i = 0; i < todo.length && i < 5000; i += 1) {
    for (const e of await readdir(path.join(dir, todo[i]), { withFileTypes: true }).catch(() => [])) {
      const at = todo[i] ? `${todo[i]}/${e.name}` : e.name;
      if (e.isDirectory()) todo.push(at); else if (names.has(e.name.toLowerCase())) (out[e.name.toLowerCase()] ||= []).push(at);
    }
  }
  return out;
}

/** `[{song, file, path, state, found?}]`. state: 'ok', 'unsent' (Drive itself does not have it),
 *  'missing', 'moved' (the same file in another folder), 'cloud' (listed, cannot be read), 'other'. */
export async function compare(dir, wanted, tell = () => {}) {
  const out = []; let n = 0;
  for (const w of wanted) {
    tell(n += 1, wanted.length); const one = { song: w.song, file: w.file, path: w.path }; out.push(one);
    if (!w.path || !safe(w.path)) { one.state = 'unsent'; continue; }
    const file = path.join(dir, ...w.path.split('/'));
    const s = await stat(file).catch(() => null);
    if (!s?.isFile()) { one.state = 'missing'; continue; }
    if (s.size !== w.bytes) { one.state = 'other'; continue; }
    try { one.state = await sha256(file) === w.sha256 ? 'ok' : 'other'; } catch { one.state = 'cloud'; }
  }
  const lost = out.map((o, i) => [o, wanted[i]]).filter(([o]) => o.state === 'missing');
  if (lost.length) {
    const name = (w) => w.path.split('/').at(-1).toLowerCase(); const seen = await elsewhere(dir, new Set(lost.map(([, w]) => name(w))));
    for (const [o, w] of lost) for (const at of seen[name(w)] || []) {
      const f = path.join(dir, ...at.split('/'));
      if (o.state === 'missing' && (await stat(f).catch(() => null))?.size === w.bytes && await sha256(f).catch(() => '') === w.sha256) { o.state = 'moved'; o.found = at; }
    }
  }
  return out;
}
