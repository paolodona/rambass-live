// Which pedal sound comes when: the arithmetic of the pedal editor. Pure.
import { rulerBar } from '../lib/clock.js';

let made = 0;
const newId = () => `p${Date.now().toString(36)}-${made += 1}`;
export const toRows = (changes) => (changes || []).map((c) => ({ id: newId(), bar: c.bar, memory: c.memory, name: c.name || '' }));
export const newRow = (bar, last = {}) => ({ id: newId(), bar, memory: last.memory || '', name: last.name || '' });
export const inOrder = (rows) => [...rows].sort((a, b) => a.bar - b.bar);
export const toSend = (rows) => inOrder(rows).map(({ bar, memory, name }) => ({ bar, memory: memoryName(memory) || memory.trim(), name: name.trim() }));
export const sameChanges = (a, b) => JSON.stringify(toSend(a)) === JSON.stringify(toSend(b));

/** "u3-2" -> "U03-2"; '' when the pedal has no such sound. The server has the last word. */
export function memoryName(text) {
  const m = /^\s*([UP])(\d{1,2})-([1-4])\s*$/i.exec(text || '');
  if (!m) return '';
  const letter = m[1].toUpperCase(); const bank = Number(m[2]);
  return bank >= 1 && bank <= (letter === 'U' ? 50 : 25) ? `${letter}${String(bank).padStart(2, '0')}-${m[3]}` : '';
}

/** {row id: sentence} for what cannot be saved. */
export function problems(rows, facts) {
  const bad = {}; const seen = new Set(); const bars = Number(facts.bars) || 0;
  for (const r of inOrder(rows)) {
    if (!Number.isInteger(r.bar) || r.bar < 1) bad[r.id] = `The first bar of the song is ${rulerBar(1, facts)}.`;
    else if (bars && r.bar > bars) bad[r.id] = `The band stops at bar ${rulerBar(bars, facts)}.`;
    else if (seen.has(r.bar)) bad[r.id] = `There is another change at bar ${rulerBar(r.bar, facts)}.`;
    else if (!memoryName(r.memory)) bad[r.id] = r.memory.trim() ? 'Sounds are called U01-1 to U50-4 and P01-1 to P25-4, as on the pedal.' : 'Choose a sound.';
    seen.add(r.bar);
  }
  return bad;
}

/** The changes under the section they fall in: [{section | null, rows, coming}]. `coming` is the
 *  sound that is on when the section starts, so nobody has to scroll back for it. */
export function bySection(rows, sections) {
  const parts = [{ section: null, rows: [], coming: null },
    ...[...(sections || [])].sort((a, b) => a.bar - b.bar || a.beat - b.beat).map((section) => ({ section, rows: [], coming: null }))];
  for (const row of inOrder(rows)) [...parts].reverse().find((p) => !p.section || p.section.bar <= row.bar).rows.push(row);
  let on = null;
  for (const part of parts) { part.coming = on; on = part.rows[part.rows.length - 1] || on; }
  return parts.filter((p) => p.section || p.rows.length);
}

/** The stage sheet: one line per change, with the part of the song it comes in. */
export function sheet(changes, song) {
  return bySection(toRows(changes), song.sections).flatMap((p) => p.rows.map((r) => ({
    bar: rulerBar(r.bar, song.facts), memory: r.memory, name: r.name, part: p.section ? p.section.name : '' })));
}
