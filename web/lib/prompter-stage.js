// The teleprompter's screen: big white words that go up by one line as soon as the top one has
// passed, the count-in in digits, and the bars left in a long part without singing. The site's
// preview and Ramba Player on stage both draw it with this file (style: prompter.css).
import { h, fill } from './dom.js';
import { barsToWait, countIn, scrolled, sung } from './prompter.js';

export const SIZES = [7, 9, 11, 13, 16, 19];           // of a hundred parts of the screen's height

/** `{el, show(seconds), size(n), open(song)}`: only the screen. */
export function prompterStage() {
  const words = h('div', { class: 'tp-words', lang: 'it' });
  const wait = h('p', { class: 'tp-wait' });
  const digit = h('b', {}); const pips = h('span', {}); const count = h('div', { class: 'tp-count', hidden: true, 'aria-hidden': 'true' }, digit, pips);
  const el = h('div', { class: 'tp', role: 'group', 'aria-label': 'Teleprompter' }, words, wait, count);
  let lines = []; let bar = 0; let rows = []; let now = -2; let last = 0; let clicks = []; let zero = 0;
  function show(t) {
    last = t;
    const up = scrolled(lines, t); const i = Math.floor(up);
    const a = rows[i]?.offsetTop || 0; const b = rows[i + 1]?.offsetTop ?? a;
    words.style.transform = `translateY(${-(a + (b - a) * (up - i))}px)`;
    const on = sung(lines, t);
    if (on !== now) { rows[now]?.classList.remove('now'); rows[on]?.classList.add('now'); now = on; }
    const c = countIn(clicks, zero, t);
    count.hidden = !c; el.classList.toggle('counting', !!c);
    if (c) {
      digit.textContent = String(c.beat); pips.textContent = Array.from({ length: c.bars }, (_, k) => (k < c.bar ? '●' : '○')).join(' ');
      count.classList.toggle('last', c.last); count.style.setProperty?.('--fresh', c.fresh.toFixed(3));
    }
    const left = c ? 0 : barsToWait(lines, t, bar); const text = left ? `${left} ${left === 1 ? 'bar' : 'bars'}` : '';
    if (wait.textContent !== text) wait.textContent = text;
  }
  return {
    el, show,
    /** `song`: what GET /teleprompter says. */
    open(song) {
      lines = song.lines; bar = song.bar_seconds; clicks = song.clicks || []; zero = song.count_in || 0; now = -2;
      rows = lines.map((l) => h('p', {}, l.parts.map((p) => p.text).join(' ')));
      fill(words, rows.length ? rows : h('p', {}, 'No timed words yet')); show(last);
    },
    size(n) { el.style.setProperty?.('--tp', `${SIZES[n]}cqh`); show(last); },
  };
}
