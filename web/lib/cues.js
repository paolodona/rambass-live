// Reading lyric files: .srt and .vtt (seconds) and .md (bars). Pure.
import { barToShow } from './clock.js';

const TIME = /(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})/;
const ARROW = new RegExp(`${TIME.source}\\s*-->\\s*${TIME.source}`);
const secs = (h, m, s, ms) => Number(h || 0) * 3600 + Number(m) * 60 + Number(s) + Number(ms.padEnd(3, '0')) / 1000;

export function parseSrt(text) {
  const cues = [];
  for (const block of String(text).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').split(/\n[ \t]*\n/)) {
    const lines = block.split('\n');
    const at = lines.findIndex((l) => ARROW.test(l));
    if (at < 0) continue;
    const m = ARROW.exec(lines[at]);
    const words = lines.slice(at + 1).join('\n').replace(/<\/?(i|b|u|font|c|v)([ .][^>]*)?>/gi, '').trim();
    if (words) cues.push({ start: secs(m[1], m[2], m[3], m[4]), end: secs(m[5], m[6], m[7], m[8]), text: words });
  }
  return cues.sort((a, b) => a.start - b.start);
}

const BAR = /^\[\s*bar\s+(\d+)(?:[.:](\d+(?:\.\d+)?))?\s*\]\s*(.*)$/i;

export function parseBars(text, facts) {
  const cues = [];
  let current = null;
  for (const raw of String(text).split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const m = BAR.exec(line);
    if (m) {
      current = { bar: Number(m[1]), beat: Number(m[2] || 1), lines: [] };
      cues.push(current);
    }
    const words = m ? m[3].trim() : line;
    // Anything before the first [bar] is a note to the writer, not a lyric.
    if (current && words && !/^(image:|blank$)/i.test(words)) current.lines.push(words);
  }
  return cues.map((cue, i) => ({
    bar: cue.bar, beat: cue.beat, text: cue.lines.join('\n'),
    start: barToShow(cue.bar, cue.beat, facts),
    end: cues[i + 1] ? barToShow(cues[i + 1].bar, cues[i + 1].beat, facts) : Infinity,
  })).filter((cue) => cue.text);
}

export function parseLyrics(path, text, facts) {
  return /\.md$/i.test(path) ? parseBars(text, facts) : parseSrt(text);
}

/** Index of the line being sung at `time`, or -1 in a gap. */
export function cueAt(cues, time) {
  let found = -1;
  for (let i = 0; i < cues.length && cues[i].start !== null && cues[i].start <= time; i += 1) found = i;
  return found >= 0 && time < cues[found].end ? found : -1;
}
