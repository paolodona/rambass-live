// Made-up data in the shapes of docs/hosted.md, for developing the pages and for the tests.
// Never served in production: the /web mount refuses anything under tests/. Song titles are
// the band's; people, comments and states are invented.
const P = ['facts', 'drums', 'backing', 'count_in', 'lyrics', 'video', 'pedal', 'rehearsed'];
const TITLE = { facts: 'Song facts', drums: 'Drums', backing: 'Backing track', count_in: 'Count-in', lyrics: 'Lyrics', video: 'Video', pedal: 'Pedal changes', rehearsed: 'Rehearsed' };
const NEXT = {
  facts: 'Count how many bars the band plays and fill that in.', drums: 'Get the drum part out of the recording.',
  backing: 'Mix the backing track and upload it.', count_in: 'Make the stick clicks before bar 1.',
  lyrics: 'Write the words and time them to the song.', video: 'Make the video from the lyrics.',
  pedal: 'Write down which sound each section needs.', rehearsed: 'Play it through with everything running.',
};
const LISTEN = {
  facts: 'Check the tempo, the length and the sections, then mark it as done.', drums: 'Listen to the drums, note what is wrong, then mark it as done.',
  backing: 'Listen to the backing track from start to end, then mark it as done.', count_in: 'Listen to the count-in, then mark it as done.',
  lyrics: 'Watch the words against the song, then mark it as done.', video: 'Watch the video with the song, then mark it as done.',
  pedal: 'Check the pedal changes, then mark it as done.', rehearsed: 'Something changed since you rehearsed it. Play it through again.',
};
const SKILL = { facts: 'facts', drums: 'drums', backing: 'mix', count_in: 'mix', lyrics: 'words', video: 'video', pedal: 'pedal', rehearsed: 'band' };

export const me = { email: 'anna@example.com', name: 'Anna', is_admin: true };

// a approved, n needs_listen, c check again, i in progress, m missing, - does not apply
const SET = [
  ['diversamente-giovani/02-formaygrana', 'ForMayGrana', 'a-aaaanm', 4.1], ['tutti-in-fila/03-tutti-in-fila', 'Tutti in Fila', 'nimmmmmm', 5.2],
  ['diversamente-giovani/06-il-phurgone', 'Il Phurgone', 'a-anccim', 3.6], ['tutti-in-fila/09-manlio', 'Manlio', 'ncmainmm', 5.3],
  ['diversamente-giovani/10-superman', 'Superman', 'i-mnimmm', 0], ['diversamente-giovani/07-orologiaio', 'Orologiaio', 'i-mnmmmm', 1.5],
  ['diversamente-giovani/05-itturfiatrugoy', 'Itturfiatrugoy', 'a-aaaaaa', 4], ['covers/01-the-final-countdown', 'The Final Countdown', 'immmmmmm', 0],
  ['covers/02-18-and-life', '18 and Life', 'immmmmmm', 0], ['tutti-in-fila/07-la-canzone-del-tonno', 'La Canzone del Tonno', '-----m-m', 2],
  ['tutti-in-fila/04-ampiamente-contestabile', 'Ampiamente Contestabile', 'mmmmmmmm', 0], ['tutti-in-fila/06-la-vera-storia-del-vibratore', 'La Vera Storia del Vibratore', 'mmmmmmmm', 0],
  ['tutti-in-fila/08-skizzo-sonovabic', 'Skizzo Sonovabic', 'mmmmmmmm', 0], ['diversamente-giovani/12-mandami-un-faxe', 'Mandami un Faxe', 'i-mnmmmm', 0],
  ['diversamente-giovani/04-bambolina', 'Bambolina', 'i-mnmmmm', 3.4], ['diversamente-giovani/11-se-sei-felice', 'Se Sei Felice', '-----a-n', 1.8],
  ['tutti-in-fila/02-i-puffi', 'I Puffi', 'mmmmmmmm', 0], ['diversamente-giovani/13-la-ragazza-da-milano', 'La Ragazza da Milano', 'a-anaanm', 6.5],
];
const STATE = { a: 'approved', n: 'needs_listen', c: 'needs_listen', i: 'in_progress', m: 'missing' };

function row([ref, title, codes, minutes], position) {
  const pieces = P.map((key, i) => [key, codes[i]]).filter(([, c]) => c !== '-').map(([key, c]) => ({
    key, state: STATE[c], check_again: c === 'c', claimed_by: ref.endsWith('manlio') && key === 'drums' ? 'Paolo' : null }));
  return { ref, title, album: ref.split('/')[0], origin: codes[1] === '-' ? 'backing-track' : 'extracted', position, minutes: minutes || null,
    approved: pieces.filter((p) => p.state === 'approved').length, total: pieces.length, pieces };
}

const OUTPUTS = {
  facts: [['source/song.wav', 'audio', 'Original recording']],
  drums: [['qa/candidate.wav', 'audio', 'New drums, to listen to'], ['midi/drums-restored.mid', 'midi', 'Drum MIDI to use in Reaper'], ['midi/drums-raw.mid', 'midi', 'Working file: first take'], ['stems/drums.wav', 'audio', 'Drums from the recording'], ['qa/review.md', 'text', 'Review notes']],
  backing: [['render/song.wav', 'audio', 'Backing track'], ['source/song.wav', 'audio', 'Original recording']],
  count_in: [['render/sticks.wav', 'audio', 'Count-in']],
  lyrics: [['lyrics.srt', 'text', 'Lyrics'], ['lyrics.draft.srt', 'text', 'Lyrics draft, not checked'], ['stems/vocals.wav', 'audio', 'Vocals from the recording']],
  video: [['video/song.mp4', 'video', 'Video']],
  pedal: [['midi/gx100.mid', 'midi', 'Pedal changes']], rehearsed: [],
};

export function createState() {
  const rows = SET.map((s, i) => row(s, i + 1));
  const overlay = new Map();
  const files = new Map();
  const state = {
    rows, overlay, files, prepared: new Set(), conflictNext: null,
    set() {
      const todo = rows.flatMap((s) => s.pieces.filter((p) => p.state !== 'approved').map((p) => ({ ref: s.ref, piece: p.key, piece_title: TITLE[p.key], title: s.title,
        next_action: p.state === 'needs_listen' ? LISTEN[p.key] : NEXT[p.key], skill: p.state === 'needs_listen' ? 'listen' : SKILL[p.key], ready: p.state === 'needs_listen' }))).sort((a, b) => b.ready - a.ready).slice(0, 40);
      return { title: 'Ramba S.S., the set', order: rows, excluded: [{ ...row(['tutti-in-fila/10-la-canzone-del-solero', 'La Canzone del Solero', '--------', 0], null) }],
        totals: { approved: rows.reduce((n, s) => n + s.approved, 0), total: rows.reduce((n, s) => n + s.total, 0) }, todo };
    },
    page(ref) {
      const at = rows.findIndex((s) => s.ref === ref);
      if (at < 0) return null;
      const s = rows[at];
      const extra = overlay.get(ref) || { version: 'v1', comments: {}, facts: { bpm: 60, key: '', bars: ref.endsWith('manlio') ? 78 : 0, count_in_bars: 2, time_signature: '4/4', notes: 'The verses are side-stick.' } };
      overlay.set(ref, extra);
      // Manlio: the album is half a step above the gig, so its recorded files carry the shift.
      const shift = ref.endsWith('manlio') ? -1 : 0;
      const moved = (path) => shift && /^(source|practice)\/|^qa\/in-context\.wav$|^stems\/(?!drums\.|parts\/)/.test(path);
      return { ...s, version: extra.version, facts: extra.facts, pitch: shift ? { shift } : {},
        on_click: { path: 'render/song.wav', why: '', kind: null, params: {} },
        sections: [{ name: 'theme-intro', bar: 1, beat: 1 }, { name: 'verse-1', bar: 6, beat: 1 }, { name: 'verse-2', bar: 20, beat: 3 }],
        prev: rows[at - 1] ? rows[at - 1].ref : null, next: rows[at + 1] ? rows[at + 1].ref : null,
        pieces: s.pieces.map((p) => ({ ...p, title: TITLE[p.key], fingerprint: `fp-${p.key}`,
          summary: p.state === 'missing' ? `Nothing here yet.` : p.key === 'facts' ? `60 BPM in 4/4, ${extra.facts.bars || 'no'} bars.` : 'The file is here.',
          blocked_by: [], warnings: [], ...(p.key === 'drums' && p.state !== 'missing' ? { studio: 'old' } : {}),
          next_action: p.state === 'approved' ? '' : p.state === 'needs_listen' ? LISTEN[p.key] : NEXT[p.key],
          outputs: p.state === 'missing' ? [] : OUTPUTS[p.key].filter(([path]) => p.key !== 'lyrics' || p.state !== 'in_progress' || path !== 'lyrics.srt').map(([path, kind, label]) => ({ path, kind, label, ...(moved(path) ? { shift } : {}) })),
          approved_by: p.state === 'approved' ? 'Paolo' : null, approved_at: p.state === 'approved' ? '2026-12-20T18:00:00Z' : null,
          comments: extra.comments[p.key] || (p.key === 'drums' && ref.endsWith('manlio') ? [{ id: 1, piece: 'drums', text: 'The crash at bar 34 is late. <b>Really</b> <img src=x onerror=alert(1)>', author: 'Paolo', mine: false, created_at: '2026-12-21T10:00:00Z' }] : []),
          drive: p.state === 'missing' ? null : { state: p.key === 'video' ? 'waiting' : 'synced' } })) };
    },
  };
  return state;
}

export const drive = {
  state: 'ok', headline: 'Google Drive is up to date', detail: 'Files go to the band folder by themselves.', is_admin: true, folder_url: 'https://drive.google.com/drive/', last_checked_at: '2026-12-22T08:00:00Z',
  counts: { synced: 41, waiting: 2, failed: 0, conflict: 1, missing: 0 },
  steps: [{ key: 'connect', title: 'Connect the account that writes', done: true, help: '' }, { key: 'reader', title: 'Upload the reader key', done: true, help: '' }, { key: 'move', title: 'Move the folder into the band folder', done: false, help: 'In Drive, drag Rambass Live into the folder you share with the band.' }],
  problems: [], attention: [{ id: 7, kind: 'conflict', ref: 'tutti-in-fila/09-manlio', path: 'lyrics.srt', name: 'lyrics.srt', message: 'Changed here and in Drive. Both versions are kept.', actions: [{ action: 'use_drive', label: 'Use the Drive version' }, { action: 'use_site', label: 'Use the site version' }] }],
  skipped: [{ name: 'notes.docx', where: 'Songs/Manlio', message: 'The site does not use this kind of file.' }], inbox_count: 2, account: 'admin@example.com', reader_email: 'reader@example.com', free_bytes: 9.2e9,
};
export const inbox = { files: [
  { id: 'a1', name: 'Bambolina base v2.wav', size: 48000000, modified_at: '2026-12-21T19:00:00Z', author: 'Luca', state: 'new', ref: 'diversamente-giovani/04-bambolina', message: '' },
  { id: 'a2', name: 'superman.srt', size: 4000, modified_at: '2026-12-21T19:00:00Z', author: 'Luca', state: 'failed', ref: null, message: 'The file has no timed lines in it.' }] };

export const history = [
  { id: 3, ref: 'x', path: 'lyrics.srt', sha256: 'c', size: 900, author: 'Anna', source: 'site', note: 'Second verse fixed', created_at: '2026-12-22T07:00:00Z', removed: false, restorable: true },
  { id: 2, ref: 'x', path: 'lyrics.srt', sha256: 'b', size: 900, author: 'Luca', source: 'drive', note: '', created_at: '2026-12-20T07:00:00Z', removed: false, restorable: true },
  { id: 1, ref: 'x', path: 'render/song.wav', sha256: 'a', size: 90000000, author: 'Paolo', source: 'cli', note: '', created_at: '2026-12-01T07:00:00Z', removed: false, restorable: false }];

export const SRT = Array.from({ length: 14 }, (_, i) => {
  const t = (s) => `00:00:${String(Math.floor(s)).padStart(2, '0')},${String(Math.round((s % 1) * 1000)).padStart(3, '0')}`;
  const words = ['Prima frase di prova', 'e la seconda arriva subito', 'CHE BELLO!', '(la terza?)', '<img src=x onerror=alert(1)>', 'una riga lunga abbastanza da andare a capo su un telefono', 'E poi si riparte...'];
  return `${i + 1}\r\n${t(8 + i * 1.5)} --> ${t(9.4 + i * 1.5)}\r\n${words[i % 7]}`;
}).join('\r\n\r\n');

/** A little MIDI file: kick and snare for `bars` bars, or program changes. */
export function midi({ bars = 8, patches = false } = {}) {
  const vlq = (n) => { const out = [n & 127]; while ((n >>= 7)) out.unshift((n & 127) | 128); return out; };
  const ev = [0, 0xff, 0x58, 4, 4, 2, 24, 8]; let last = 0;
  const at = (tick, ...bytes) => { ev.push(...vlq(tick - last), ...bytes); last = tick; };
  for (let b = 0; b < bars; b += 1) {
    if (patches) { if (b % 4 === 0) at(b * 1920, 0xc0, b); continue; }
    for (let q = 0; q < 4; q += 1) { const n = q % 2 ? 38 : 36; at(b * 1920 + q * 480, 0x99, n, 100); at(b * 1920 + q * 480 + 60, 0x99, n, 0); }
  }
  ev.push(0, 0xff, 0x2f, 0);
  const n = ev.length;
  return new Uint8Array([77, 84, 104, 100, 0, 0, 0, 6, 0, 0, 0, 1, 1, 224, 77, 84, 114, 107, n >>> 24, (n >> 16) & 255, (n >> 8) & 255, n & 255, ...ev]);
}

/** A quiet beep each second, as a WAV. */
export function wav(seconds = 32, rate = 8000) {
  const n = seconds * rate; const buf = Buffer.alloc(44 + n);
  buf.write('RIFF', 0); buf.writeUInt32LE(36 + n, 4); buf.write('WAVEfmt ', 8); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(rate, 24); buf.writeUInt32LE(rate, 28); buf.writeUInt16LE(1, 32); buf.writeUInt16LE(8, 34); buf.write('data', 36); buf.writeUInt32LE(n, 40);
  for (let i = 0; i < n; i += 1) buf[44 + i] = 128 + (i % rate < 400 ? Math.round(12 * Math.sin(i / 3)) : 0);
  return buf;
}
export { TITLE, P };
