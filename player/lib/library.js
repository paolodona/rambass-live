// The shows on this computer. A gig file is unpacked once, every file checked against the checksum
// the site gave it, and only then put in its place: a half-copied show is never there.
import { createHash } from 'node:crypto';
import { createReadStream, createWriteStream } from 'node:fs';
import { mkdir, open, readFile, readdir, rename, rm, stat, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';

export const FORMAT = 1;
export class ShowError extends Error {}
const bad = (why) => new ShowError(why);

/** A path inside a show that is safe to write: no way out of the folder. */
export const safe = (name) => typeof name === 'string' && name.length < 300 && !/[\\:*?"<>|\0]/.test(name) && name.split('/').every((p) => p && p !== '.' && p !== '..' && !/[. ]$/.test(p));

/** The files of an uncompressed zip, `[{name, size, at}]`. The site compresses nothing. */
export async function contents(handle, length) {
  const read = async (at, size) => {
    if (at < 0 || at + size > length) throw bad('This file is not complete. Download it again.');
    const b = Buffer.alloc(size); await handle.read(b, 0, size, at); return b;
  };
  const tail = await read(Math.max(0, length - 100), Math.min(100, length));
  const end = tail.lastIndexOf(Buffer.from('PK\x05\x06'));
  if (end < 0) throw bad('This file is not complete, or it is not a show. Download it again.');
  let count = tail.readUInt16LE(end + 10); let size = tail.readUInt32LE(end + 12); let from = tail.readUInt32LE(end + 16);
  const big = tail.lastIndexOf(Buffer.from('PK\x06\x06'));
  if (big >= 0 && from === 0xffffffff) { count = Number(tail.readBigUInt64LE(big + 32)); size = Number(tail.readBigUInt64LE(big + 40)); from = Number(tail.readBigUInt64LE(big + 48)); }
  if (size > 1 << 24) throw bad('This is not a show.');
  const list = await read(from, size); const files = [];
  for (let p = 0, i = 0; i < count; i += 1) {
    if (list.readUInt32LE(p) !== 0x02014b50) throw bad('This file is damaged. Download it again.');
    if (list.readUInt16LE(p + 10) !== 0) throw bad('This is not a show from the site.');
    const n = list.readUInt16LE(p + 28); const extra = list.readUInt16LE(p + 30);
    const name = list.toString('utf8', p + 46, p + 46 + n);
    let at = list.readUInt32LE(p + 42);
    if (at === 0xffffffff) at = Number(list.readBigUInt64LE(p + 46 + n + 4));
    if (!safe(name)) throw bad('This is not a show from the site.');
    const head = await read(at, 30);
    files.push({ name, size: list.readUInt32LE(p + 24), at: at + 30 + head.readUInt16LE(26) + head.readUInt16LE(28) });
    p += 46 + n + extra + list.readUInt16LE(p + 32);
  }
  return files;
}

const files = (show) => show.songs.flatMap((s) => Object.values(s.files || {}));

export function check(show) {
  if (show?.format !== FORMAT) throw bad(show?.format > FORMAT ? 'This show is newer than this player. Install the newest player first.' : 'This is not a show.');
  if (!/^[0-9a-f]{16}$/.test(show.id) || !Array.isArray(show.songs) || !show.songs.length) throw bad('There are no songs in this show.');
  if (!files(show).every((f) => safe(f.path) && f.path.startsWith('media/'))) throw bad('This is not a show from the site.');
  if (show.drive && !(Array.isArray(show.drive) && show.drive.every((d) => d && typeof d.sha256 === 'string'))) throw bad('This is not a show from the site.');
  return show;
}

export async function sha256(file) {
  const hash = createHash('sha256');
  await pipeline(createReadStream(file, { highWaterMark: 1 << 20 }), hash);
  return hash.digest('hex');
}

/** Unpack `file` into `shows/<id>`. `tell(part)` hears how far it is, from 0 to 1. */
export async function take(file, shows, tell = () => {}) {
  const handle = await open(file, 'r');
  const tmp = path.join(shows, `.coming-${process.pid}-${Date.now()}`);
  try {
    const { size } = await handle.stat();
    const list = await contents(handle, size);
    const entry = (name) => list.find((f) => f.name === name);
    const about = entry('show.json');
    if (!about || about.size > 1 << 26) throw bad('This is not a show.');
    const text = Buffer.alloc(about.size); await handle.read(text, 0, about.size, about.at);
    let show; try { show = check(JSON.parse(text.toString('utf8'))); } catch (err) { throw err instanceof ShowError ? err : bad('This file is damaged. Download it again.'); }
    const target = path.join(shows, show.id);
    if (!(await verify(target, show)).length) { await writeFile(path.join(target, 'show.json'), text); return show; }
    let done = 0;
    for (const f of files(show)) {
      const found = entry(f.path);
      if (!found || found.size !== f.bytes) throw bad(`${f.path} is not complete. Download the show again.`);
      const out = path.join(tmp, ...f.path.split('/'));
      await mkdir(path.dirname(out), { recursive: true });
      const hash = createHash('sha256');
      const count = new Transform({ transform(chunk, _e, next) { hash.update(chunk); done += chunk.length; tell(done / size); next(null, chunk); } });
      if (found.size) await pipeline(createReadStream(file, { start: found.at, end: found.at + found.size - 1, highWaterMark: 1 << 20 }), count, createWriteStream(out, { flush: true }));
      else await writeFile(out, '');
      if (f.sha256 && hash.digest('hex') !== f.sha256) throw bad(`${f.path} was damaged on the way. Download the show again.`);
    }
    await mkdir(tmp, { recursive: true });
    await writeFile(path.join(tmp, 'show.json'), text);
    await rm(target, { recursive: true, force: true });      // only ever a folder of ours, and a broken one
    await rename(tmp, target);
    return show;
  } finally {
    await handle.close();
    await rm(tmp, { recursive: true, force: true });
  }
}

/** What is wrong with the files of a show on this disk: a list of sentences, empty when all is well. */
export async function verify(folder, show) {
  const out = [];
  for (const f of files(show)) {
    const file = path.join(folder, ...f.path.split('/'));
    try {
      if ((await stat(file)).size !== f.bytes || (f.sha256 && (await sha256(file)) !== f.sha256)) out.push(`${f.path} is damaged.`);
    } catch { out.push(`${f.path} is not there.`); }
  }
  return out;
}

export async function load(shows, id) {
  if (!/^[0-9a-f]{16}$/.test(id || '')) return null;
  try { return check(JSON.parse(await readFile(path.join(shows, id, 'show.json'), 'utf8'))); } catch { return null; }
}

/** Every show here, the newest first: `[{id, name, made, songs}]`. */
export async function list(shows) {
  const ids = await readdir(shows).catch(() => []);
  const found = (await Promise.all(ids.map((id) => load(shows, id)))).filter(Boolean);
  return found.map((s) => ({ id: s.id, name: s.name, made: s.made, songs: s.songs.length })).sort((a, b) => (a.made < b.made ? 1 : -1));
}
