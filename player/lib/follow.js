// The show kept up to date from the folder Google Drive syncs, never from the network. The site
// writes `Show/<setlist>.json` there: the show as in a gig file, and where in the folder each of its
// files is. A new version is built beside the old one, every file checked against its checksum, and
// takes its place only when it is whole.
import { createHash } from 'node:crypto';
import { createReadStream, createWriteStream } from 'node:fs';
import { copyFile, link, mkdir, readFile, readdir, rename, rm, stat, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { check, load, safe, sha256, verify } from './library.js';

const filesOf = (show) => show.songs.flatMap((s) => Object.entries(s.files || {}).map(([role, f]) => ({ ...f, song: s.title, role })));

/** The list in the folder for this setlist; null when there is none that can be read. */
export async function published(dir, setlist = 'gig') {
  if (!safe(setlist) || setlist.includes('/')) return null;
  try { return check(JSON.parse(await readFile(path.join(dir, 'Show', `${setlist}.json`), 'utf8'))); } catch { return null; }
}

/** Copy, and say whether what arrived is the file. */
async function copied(from, to, want) {
  const hash = createHash('sha256');
  const through = new Transform({ transform(chunk, _e, next) { hash.update(chunk); next(null, chunk); } });
  try { await pipeline(createReadStream(from, { highWaterMark: 1 << 20 }), through, createWriteStream(to, { flush: true })); } catch { return false; }
  return hash.digest('hex') === want;
}

/** `{state, show?, missing?}`. state: 'none' (no list), 'same', 'new', 'waiting' (for Drive or the
 *  site), 'stopped'. `current` is the show in use, `damaged` says its files need putting right. */
export async function follow(dir, shows, current, { damaged = false, stop = () => false, tell = () => {} } = {}) {
  const next = await published(dir, current?.setlist);
  if (!next) return { state: 'none' };
  const newer = !current || Date.parse(next.made) > Date.parse(current.made);
  if (!newer && !(damaged && next.id === current.id)) return { state: 'same' };
  const target = path.join(shows, next.id);
  const show = { ...next, followed: true };
  const done = async () => {
    // Loudness is set across the whole set: it holds while every sound is the same.
    const sounds = (s) => filesOf(s).filter((f) => f.role === 'backing').map((f) => f.sha256).sort().join();
    if (current && current.id !== show.id && sounds(current) === sounds(show)) await copyFile(path.join(shows, current.id, 'levels.json'), path.join(target, 'levels.json')).catch(() => {});
    await writeFile(path.join(target, 'show.json.new'), JSON.stringify(show));
    await rename(path.join(target, 'show.json.new'), path.join(target, 'show.json'));
    await tidy(shows, show, current);
    return { state: show.id === current?.id ? 'same' : 'new', show };
  };
  if (await load(shows, next.id) && !(await verify(target, next)).length) return done();

  // What is on this computer already, and where the rest is in the folder.
  const here = new Map(current ? filesOf(current).map((f) => [f.sha256, path.join(shows, current.id, ...f.path.split('/'))]) : []);
  const there = new Map((next.drive || []).filter((d) => d.path && safe(d.path)).map((d) => [d.sha256, path.join(dir, ...d.path.split('/'))]));
  const wanted = filesOf(next); const from = []; const missing = [];
  for (const f of wanted) {
    const mine = here.get(f.sha256);
    if (mine && await sha256(mine).catch(() => '') === f.sha256) { from.push({ mine }); continue; }
    const drive = there.get(f.sha256);
    // Sizes first: nothing is copied while anything is still on its way.
    if (drive && (await stat(drive).catch(() => null))?.size === f.bytes) from.push({ drive }); else missing.push(`${f.song}: ${f.role}`);
  }
  if (missing.length) return { state: 'waiting', missing };

  const tmp = path.join(shows, `.coming-${process.pid}-${Date.now()}`);
  try {
    for (const [i, f] of wanted.entries()) {
      if (stop()) return { state: 'stopped' };
      tell(i + 1, wanted.length);
      const out = path.join(tmp, ...f.path.split('/'));
      await mkdir(path.dirname(out), { recursive: true });
      const { mine, drive } = from[i];
      // A second name for the same file costs no room on the disk.
      if (mine) await link(mine, out).catch(() => copyFile(mine, out));
      else if (!(await copied(drive, out, f.sha256))) return { state: 'waiting', missing: [`${f.song}: ${f.role}`] };
    }
    await mkdir(tmp, { recursive: true });
    await rm(target, { recursive: true, force: true });
    await rename(tmp, target);
    return await done();
  } finally {
    await rm(tmp, { recursive: true, force: true });
  }
}

/** Keep the new one and the one before; older ones this has made go. */
async function tidy(shows, show, previous) {
  for (const id of await readdir(shows).catch(() => [])) {
    if (id === show.id || id === previous?.id) continue;
    const old = await load(shows, id);
    if (old?.followed && old.setlist === show.setlist) await rm(path.join(shows, id), { recursive: true, force: true });
  }
}
