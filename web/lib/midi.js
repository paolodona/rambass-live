// Enough of a MIDI reader to say what is in a file: hits per drum per bar, or the patch
// changes in order. Our files put musical bar 1 at tick 0. Pure.

const DRUMS = {
  35: 'Kick', 36: 'Kick', 37: 'Side-stick', 38: 'Snare', 40: 'Snare', 39: 'Clap', 42: 'Closed hi-hat',
  44: 'Foot hi-hat', 46: 'Open hi-hat', 41: 'Low tom', 43: 'Low tom', 45: 'Mid tom', 47: 'Mid tom',
  48: 'High tom', 50: 'High tom', 49: 'Crash', 57: 'Crash 2', 51: 'Ride', 59: 'Ride 2', 53: 'Ride bell',
  52: 'China', 55: 'Splash', 54: 'Tambourine', 56: 'Cowbell',
};

function events(view) {
  const text = (at, n) => String.fromCharCode(...new Uint8Array(view.buffer, view.byteOffset + at, n));
  if (view.byteLength < 14 || text(0, 4) !== 'MThd') throw new Error('Not a MIDI file');
  const ppq = view.getUint16(12);
  if (!ppq || ppq & 0x8000) throw new Error('This MIDI file has no bars');
  const out = [];
  let at = 8 + view.getUint32(4);
  while (at + 8 <= view.byteLength) {
    const end = Math.min(view.byteLength, at + 8 + view.getUint32(at + 4));
    const isTrack = text(at, 4) === 'MTrk';
    at += 8;
    if (!isTrack) { at = end; continue; }
    const varlen = () => {
      let v = 0; let b;
      do { b = view.getUint8(at); at += 1; v = (v << 7) | (b & 127); } while (b & 128);
      return v;
    };
    let tick = 0; let status = 0;
    while (at < end) {
      tick += varlen();
      const b = view.getUint8(at);
      if (b & 128) { status = b; at += 1; }
      if (status === 0xff) {
        const type = view.getUint8(at); at += 1;
        const n = varlen();
        if (type === 0x58) out.push({ tick, type: 'time', num: view.getUint8(at), den: 2 ** view.getUint8(at + 1) });
        at += n;
      } else if (status === 0xf0 || status === 0xf7) at += varlen();
      else {
        const kind = status >> 4;
        const a = view.getUint8(at);
        const two = kind !== 0xc && kind !== 0xd;
        const c = two ? view.getUint8(at + 1) : 0;
        at += two ? 2 : 1;
        if (kind === 9 && c > 0) out.push({ tick, type: 'note', note: a, velocity: c });
        if (kind === 0xb) out.push({ tick, type: 'cc', number: a, value: c });
        if (kind === 0xc) out.push({ tick, type: 'program', number: a });
      }
    }
    at = end;
  }
  return { ppq, out: out.sort((x, y) => x.tick - y.tick) };
}

export function outline(buffer) {
  const { ppq, out } = events(new DataView(buffer));
  const meters = [{ tick: 0, bar: 0, len: ppq * 4, beat: ppq }];
  for (const e of out.filter((x) => x.type === 'time')) {
    const last = meters[meters.length - 1];
    const next = { tick: e.tick, bar: last.bar + Math.round((e.tick - last.tick) / last.len),
      len: (ppq * 4 * e.num) / e.den, beat: (ppq * 4) / e.den };
    if (e.tick === last.tick) meters[meters.length - 1] = next; else meters.push(next);
  }
  const place = (tick) => {
    const m = [...meters].reverse().find((x) => x.tick <= tick) || meters[0];
    const into = (tick - m.tick) % m.len;
    return { bar: m.bar + Math.floor((tick - m.tick) / m.len) + 1, beat: into / m.beat + 1 };
  };
  const rows = new Map();
  const patches = [];
  let bars = 0; let hits = 0;
  for (const e of out) {
    if (e.type === 'time') continue;
    const { bar, beat } = place(e.tick);
    bars = Math.max(bars, bar);
    if (e.type === 'note') {
      const name = DRUMS[e.note] || `Note ${e.note}`;
      if (!rows.has(name)) rows.set(name, { name, count: 0, perBar: {} });
      const row = rows.get(name);
      row.count += 1; hits += 1;
      row.perBar[bar] = (row.perBar[bar] || 0) + 1;
    } else if (e.type === 'program') patches.push({ bar, beat, number: e.number + 1 });
  }
  return { bars, hits, rows: [...rows.values()].sort((a, b) => b.count - a.count), patches };
}
