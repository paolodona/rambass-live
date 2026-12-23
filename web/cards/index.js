// Which module draws which piece. A piece this page has never heard of still gets its outputs.
import { showOutputs } from '../lib/outputs.js';
import * as facts from './facts.js';
import * as sections from './sections.js';
import * as drums from './drums.js';
import * as backing from './backing.js';
import * as count_in from './count_in.js';
import * as lyrics from './lyrics.js';
import * as video from './video.js';
import * as pedal from './pedal.js';
import * as rehearsed from './rehearsed.js';

const CARDS = { facts, sections, drums, backing, count_in, lyrics, video, pedal, rehearsed };
export const cardFor = (key) => (Object.hasOwn(CARDS, key) ? CARDS[key]
  : { render: (el, piece, song) => showOutputs(el, piece, song) });
