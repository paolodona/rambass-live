// The screen behind the band, as the video will show it: same letters, same line breaks, same
// place. The measures come from the server, which reads them from what draws the video.
import { h, fill } from '../lib/dom.js';
import { fileUrl } from '../api.js';
import { wrap } from './lyrics-model.js';

const FONT = 'Lyrics Screen';
// The renderer's size is ascent plus descent; a browser's is the em. DejaVu: 2048 of 2384 units.
const EM = 2048 / 2384;

if (globalThis.document?.head) {
  document.head.append(h('link', { rel: 'stylesheet', href: '/web/editors/lyrics.css' }));
}

let pen = null;
function measureWith(size) {
  pen ||= document.createElement('canvas').getContext('2d');
  // The renderer measures the ink, not the room around it, and a line may miss by those pixels.
  return (text) => {
    pen.font = `700 ${size * EM}px "${FONT}", "DejaVu Sans", Verdana, sans-serif`; 
    const m = pen.measureText?.(text);
    return m ? m.actualBoundingBoxRight + m.actualBoundingBoxLeft : 0;
  };
}

/** `{el, show(seconds, cues)}`. `cues` have start and end in milliseconds. */
export function lyricStage(ref, { screen, images = [], count_in: countIn = 0 }) {
  const words = h('div', { class: 'ly-screen-words', lang: 'it' });
  const picture = h('div', { class: 'ly-screen-back' });
  const el = h('div', { class: 'ly-screen', role: 'group', 'aria-label': 'The screen behind the band' }, picture, words);
  const tall = (px) => `${(px / screen.height) * 100}cqh`;
  const room = screen.width - 2 * screen.margin;
  let last = ''; let shown = null; let fontReady = false;
  for (const image of images) image.node = h('img', { src: fileUrl(ref, image.path, image.sha256), alt: '' });

  function block(text, size) {
    const measure = measureWith(size);
    const node = h('p', {}, wrap(text, measure, room).map((row) => h('span', {}, row)));
    node.style.fontSize = tall(size * EM); node.style.lineHeight = tall(size);
    // Half of a stroke falls inside the letter, where the letter covers it.
    node.style.webkitTextStrokeWidth = tall(2 * screen.outline_width);
    const by = tall(screen.shadow);
    node.style.textShadow = `${by} ${by} 0 rgb(0 0 0 / .5)`;
    return node;
  }
  function show(seconds, cues) {
    const ms = seconds * 1000;
    const card = seconds >= 0 && seconds < countIn;
    const up = cues.filter((c) => c.start !== null && c.start <= ms && ms < (c.end ?? c.start + 2000));
    const image = images.find((i) => i.start <= seconds && seconds < i.end) || null;
    if (image !== shown) { shown = image; fill(picture, image?.node); }
    const key = JSON.stringify([card, up.map((c) => c.text), fontReady]);
    if (key === last) return;
    last = key;
    fill(words, card && block(screen.title, screen.card_font_size), up.map((c) => block(c.text, screen.font_size)));
  }
  let at = [0, []];
  globalThis.document?.fonts?.load?.(`700 40px "${FONT}"`).then(() => { fontReady = true; show(...at); }, () => {});
  return { el, show: (seconds, cues) => { at = [seconds, cues]; show(seconds, cues); } };
}
