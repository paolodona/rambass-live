// How loud each drum of the grid sounds, for one song and for everybody who opens it. It changes
// what is heard and nothing else: the part, its MIDI file and the studio recording keep every hit
// as hard as it was.
import { h, fill } from '../lib/dom.js';
import { button } from '../lib/ui.js';
import { drumName } from '../lib/kit.js';
import { drafts } from '../lib/drafts.js';

/**
 * `levels` is the kit's own `{drum: factor}`, filled in here. `save(levels, replace)` sends what
 * moved to the site and answers with the song's whole mix, others' changes in it. `use` takes the
 * site's; where it has none yet, what this browser kept from before stays and goes up with the
 * next change.
 */
export function drumLevels(ref, levels, onHear, save, onError = () => {}, onChange = () => {}) {
  const key = `${ref}.drums.levels`;
  let onSite = false;
  const take = (got) => {
    for (const drum of Object.keys(levels)) delete levels[drum];
    Object.assign(levels, got);
    onChange();
  };
  take(drafts.get(key) || {});
  const list = h('div', { class: 'dr-levels' });
  const el = h('details', { class: 'dr-more' }, h('summary', {}, 'Drum volumes'),
    h('div', { class: 'dr-inside' }, h('p', { class: 'quiet' }, 'Only for listening to the grid, and the same for everybody who opens this song. The drum part and Reaper stay as they are.'), list));
  let shown = []; let drawn = '';
  const percent = (drum) => Math.round((levels[drum] ?? 1) * 100);
  /** Send `moved`; the first time a song has any, all that is on screen, which is what was heard. */
  async function send(moved, replace = false) {
    try {
      const got = await save(onSite || replace ? moved : { ...levels, ...moved }, replace);
      onSite = true; drafts.clear(key);
      take(got); redraw();
    } catch (err) { onError(err); }
  }
  function use(saved) {
    if (!saved) return;
    onSite = true; take(saved); redraw();
  }
  /** One slider: a drum's, or `master`'s. */
  function row(drum, name = drumName(drum), label = `${name} volume`) {
    const said = h('output', {}, `${percent(drum)}%`);
    const slider = h('input', { type: 'range', min: 0, max: 150, step: 5, 'aria-label': label, 'data-focus': `level-${drum}` });
    slider.value = String(percent(drum));
    slider.addEventListener('input', () => {
      const value = Number(slider.value);
      if (value === 100) delete levels[drum]; else levels[drum] = value / 100;
      said.textContent = `${value}%`;
      onChange();
    });
    slider.addEventListener('change', () => { if (drum !== 'master') onHear(drum); return send({ [drum]: levels[drum] ?? 1 }); });
    const set = () => { slider.value = String(percent(drum)); said.textContent = `${percent(drum)}%`; };
    return Object.assign(h('label', { class: drum === 'master' ? 'dr-level dr-master' : 'dr-level' }, h('span', {}, name), slider, said), { set });
  }
  // Made once: it sits in the toolbar, and a slider built again under a finger lets go of it.
  const master = row('master', 'Drums', 'All the drums together, volume');
  const redraw = () => { master.set(); drawn = ''; draw(shown); };
  function draw(drums) {
    if (drums.join() === drawn) return;
    drawn = drums.join(); shown = drums;
    fill(list, drums.map((drum) => row(drum)), button('All back to 100%', { class: 'small', onclick: () => {
      take({}); redraw();
      return send({}, true);
    } }));
  }
  return { el, draw, use, master };
}
