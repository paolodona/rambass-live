// The one set of by-ear tools on the page. Whichever card is showing borrows it.
import { byEar } from './arrangement.js';
import { fill } from '../lib/dom.js';

let tools = null;               // {ref, view, song, started}

/** The tools of this song, made if need be, on the newest song and showing `tabs`. */
function toolsFor(song, ctx, tabs) {
  if (!tools || tools.ref !== song.ref) {
    tools?.view.stop();
    tools = { ref: song.ref, song, view: byEar(song, ctx), started: false };
  } else { tools.song = song; tools.view.update(song, ctx); }
  tools.view.mode(tabs);
  return tools;
}

/** Put them in `el`. Safe to call every time the card is drawn. */
export async function lend(el, song, ctx, tabs) {
  const there = toolsFor(song, ctx, tabs);
  if (!el.contains(there.view.el)) fill(el, there.view.el);
  if (!there.started) { there.started = true; await there.view.start(); } else there.view.attach();
}

export const view = () => tools?.view;
export const newestSong = () => tools?.song;
export function hush() { tools?.view.stop(); }
