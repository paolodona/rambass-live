// A screen that can fill the screen.
import { button } from '../lib/ui.js';

/** A button that fills the screen with `el`. An iPhone cannot, so there the page itself does it. */
export function fullScreen(el) {
  const out = button('Close full screen', { class: 'ly-out small', onclick: () => leave() });
  const leave = () => { el.classList.remove('full'); if (document.fullscreenElement) document.exitFullscreen(); };
  el.append(out);
  el.addEventListener('keydown', (event) => { if (event.key === 'Escape' && el.classList.contains('full')) { event.preventDefault(); event.stopPropagation(); leave(); } });
  document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) el.classList.remove('full'); });
  return button('Full screen', { onclick: async () => {
    el.classList.add('full');
    try { await el.requestFullscreen?.(); } catch { /* the page fills itself */ }
    out.focus();
  } });
}
