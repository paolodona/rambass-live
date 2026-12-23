// How loud each drum of the grid sounds here, for one song. It changes what is heard and nothing
// else: the part, its MIDI file and the studio recording keep every hit as hard as it was.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { drumName } from '../lib/kit.js';
import { drafts } from '../lib/drafts.js';

/** `levels` is the kit's own `{drum: factor}`, filled in here and kept in this browser. */
export function drumLevels(ref, levels, onHear) {
  const key = `${ref}.drums.levels`;
  Object.assign(levels, drafts.get(key) || {});
  const list = h('div', { class: 'dr-levels' });
  const el = h('details', { class: 'dr-more' }, h('summary', {}, 'Drum volumes'),
    h('div', { class: 'dr-inside' }, h('p', { class: 'quiet' }, 'Only for listening to the grid, kept in this browser. The drum part and the studio kit recording stay as they are.'), list));
  let shown = []; let drawn = '';
  const percent = (drum) => Math.round((levels[drum] ?? 1) * 100);
  function keep() { if (Object.keys(levels).length) drafts.set(key, { ...levels }); else drafts.clear(key); }
  function row(drum) {
    const said = h('output', {}, `${percent(drum)}%`);
    const slider = h('input', { type: 'range', min: 0, max: 150, step: 5, 'aria-label': `${drumName(drum)} volume`, 'data-focus': `level-${drum}` });
    slider.value = String(percent(drum));
    slider.addEventListener('input', () => {
      const value = Number(slider.value);
      if (value === 100) delete levels[drum]; else levels[drum] = value / 100;
      said.textContent = `${value}%`; keep();
    });
    slider.addEventListener('change', () => onHear(drum));
    return h('label', { class: 'dr-level' }, h('span', {}, drumName(drum)), slider, said);
  }
  function draw(drums) {
    if (drums.join() === drawn) return;
    drawn = drums.join(); shown = drums;
    fill(list, drums.map(row), button('All back to 100%', { class: 'small', onclick: () => {
      for (const drum of Object.keys(levels)) delete levels[drum];
      keep(); drawn = ''; draw(shown);
    } }));
  }
  return { el, draw };
}
