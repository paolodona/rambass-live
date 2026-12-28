// A newer player, only when somebody asks. The site says which is the newest and what its checksum is;
// the installer is run only when it is that file, byte by byte.
import { createHash } from 'node:crypto';
import { createWriteStream } from 'node:fs';
import { mkdir, rm } from 'node:fs/promises';
import path from 'node:path';
import { Readable, Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';

export const SITE = 'https://live.rambass.com';
const VERSION = /^\d{1,6}\.\d{1,6}\.\d{1,6}$/;
/** Where to ask. Another place only for the tests, and only on this very computer. */
export const site = (env = {}) => (/^http:\/\/127\.0\.0\.1:\d+$/.test(env.RAMBA_PLAYER_SITE || '') ? env.RAMBA_PLAYER_SITE : SITE);
export function newer(a, b) {
  const [x, y] = [a, b].map((v) => v.split('.').map(Number));
  for (let i = 0; i < 3; i += 1) if (x[i] !== y[i]) return x[i] > y[i];
  return false;
}
const offline = () => new Error('The site does not answer. Is this computer on the internet? Gig mode switches the network off: "Put everything back" brings it back. Nothing was changed.');

/** `{version, bytes, sha256, newer}` of the newest player. */
export async function look(from, mine, get = fetch) {
  let r; try { r = await get(`${from}/player.json`, { signal: AbortSignal.timeout(15_000) }); } catch { throw offline(); }
  if (r.status === 404) throw new Error('The site has no player to download right now. Nothing was changed.');
  const d = await r.json().catch(() => null);
  if (!r.ok || !VERSION.test(d?.version) || !/^[0-9a-f]{64}$/.test(d?.sha256) || !(d.bytes > 0 && d.bytes < 1e9)) throw new Error('The site gave an answer that makes no sense. Nothing was changed.');
  return { version: d.version, bytes: d.bytes, sha256: d.sha256, newer: newer(d.version, mine) };
}

/** Download it into `dir` and give the path of the installer, checked. */
export async function fetchSetup(from, found, dir, tell = () => {}, get = fetch) {
  await rm(dir, { recursive: true, force: true }); await mkdir(dir, { recursive: true });
  const file = path.join(dir, `Ramba-Player-Setup-${found.version}.exe`); const hash = createHash('sha256'); let had = 0;
  // Half a minute without a single byte is a line that is gone; a slow one may take its time.
  const quiet = new AbortController(); let timer; const alive = () => { clearTimeout(timer); timer = setTimeout(() => quiet.abort(), 30_000); };
  try {
    alive(); const r = await get(`${from}/player/${found.version}`, { signal: quiet.signal });
    if (!r.ok || !r.body) throw offline();
    const count = new Transform({ transform(chunk, _e, next) { alive(); had += chunk.length; if (had > found.bytes) { next(new Error('too long')); return; } hash.update(chunk); tell(had / found.bytes); next(null, chunk); } });
    await pipeline(Readable.fromWeb(r.body), count, createWriteStream(file, { flush: true }));
  } catch (err) { await rm(dir, { recursive: true, force: true }); throw had === found.bytes || err.message === 'too long' ? new Error('The new version did not arrive whole. Nothing was changed; try again.') : offline(); } finally { clearTimeout(timer); }
  if (had !== found.bytes || hash.digest('hex') !== found.sha256) { await rm(dir, { recursive: true, force: true }); throw new Error('The new version did not arrive whole. Nothing was changed; try again.'); }
  return file;
}

/** The arguments of PowerShell that start the installer: Windows asks its question, and it installs
 *  silently over this one and opens the player again. */
export const install = (file) => ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', `$ErrorActionPreference = 'Stop'; try { Start-Process -FilePath '${file.replaceAll("'", "''")}' -ArgumentList '--updated', '/S', '--force-run' -Verb RunAs } catch { exit 5 }`];
