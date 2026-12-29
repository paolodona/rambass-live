// The one sound a page that judges something against the grid may play. The server names it
// (`song.on_click`), and nothing here ever picks another in its place: the Sections tab once
// played the original under a click without saying so.
import { songMedia } from './outputs.js';

export const onClick = (song) => songMedia(song).find((m) => m.path === song.on_click?.path) || null;
