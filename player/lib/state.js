// Small JSON files that survive a pulled plug: written beside, then put in place.
import { mkdirSync, readFileSync, renameSync, writeFileSync, openSync, fsyncSync, closeSync } from 'node:fs';
import path from 'node:path';

export function read(file, otherwise = {}) {
  try { return JSON.parse(readFileSync(file, 'utf8')); } catch { return otherwise; }
}

export function write(file, data, { sure = false } = {}) {
  mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.new`;
  writeFileSync(tmp, JSON.stringify(data));
  if (sure) { const f = openSync(tmp, 'r+'); try { fsyncSync(f); } finally { closeSync(f); } }
  renameSync(tmp, file);
}
