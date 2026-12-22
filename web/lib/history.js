// What changed in a song, and putting an earlier version back.
import { h, fill } from './dom.js';
import { button, act, confirmDialog, problem, toast } from './ui.js';
import { person, when } from './state.js';
import { songPath } from '../api.js';

const SOURCE = { drive: 'from Google Drive', cli: 'from the studio computer', job: 'by the site' };
const entries = (data) => (Array.isArray(data) ? data : data?.history || data?.versions || data?.items || []);

const NAMES = [
  [/^song\.yaml$/, 'Song facts and settings'], [/^lyrics\.draft\./, 'Lyrics draft'], [/^lyrics\./, 'Lyrics'],
  [/^render\/sticks/, 'Count-in'], [/^render\/click/, 'Click track'], [/^render\//, 'Backing track'],
  [/^video\/.*-card\./, 'Title card'], [/^video\//, 'Video'],
  [/^midi\/gx100/, 'Pedal changes'], [/^midi\/drums/, 'Drum part'],
];
export function fileTitle(path) {
  const found = NAMES.find(([re]) => re.test(path));
  const file = String(path).split('/').pop();
  return found ? `${found[1]} (${file})` : file;
}

export function historyPanel(song, ctx) {
  const box = h('div', { class: 'history' });
  const load = async () => {
    fill(box, h('p', { class: 'loading' }, 'Looking up what changed'));
    try { draw(entries(await ctx.api(`${songPath(song.ref)}/history`))); } catch (err) {
      fill(box, problem(err), button('Try again', { onclick: load }));
    }
  };
  function draw(items) {
    if (!items.length) { fill(box, h('p', {}, 'No changes yet. Every file saved from now on is listed here.')); return; }
    const newest = new Set();
    fill(box, h('ol', { class: 'plain-list' }, items.map((v) => {
      const current = !newest.has(v.path);
      newest.add(v.path);
      const slot = h('div', { class: 'slot' });
      const what = `${fileTitle(v.path)}${v.removed ? ' was removed' : ''}`;
      const by = [person(v.author), SOURCE[v.source], when(v.created_at)].filter(Boolean).join(', ');
      const canRestore = !current && !v.removed && v.restorable !== false;
      const btn = canRestore && button('Bring back', { 'aria-label': `Bring back ${fileTitle(v.path)} from ${when(v.created_at)}`,
        onclick: async () => {
          const yes = await confirmDialog({ title: 'Bring back this version?', yes: 'Bring back',
            text: `${fileTitle(v.path)} goes back to how it was ${when(v.created_at)}. The version there now stays in this list.` });
          if (!yes) return;
          await act(btn, slot, async () => {
            await ctx.api(`${songPath(song.ref)}/restore`, { method: 'POST', json: { version_id: v.id } });
            toast('Earlier version is back');
            await ctx.refresh();
            await load();
          }, { onReload: async () => { await ctx.refresh(); await load(); } });
        } });
      const state = current && !v.removed ? 'Current' : v.restorable === false && !current ? 'Too big to keep' : '';
      return h('li', { class: 'change' }, h('div', {}, h('strong', {}, what), h('p', { class: 'quiet' }, by),
        v.note && h('p', {}, v.note)), btn || (state && h('span', { class: 'quiet' }, state)), slot);
    })));
  }
  const details = h('details', { class: 'panel', ontoggle: () => { if (details.open && !box.childNodes.length) load(); } },
    h('summary', {}, 'What changed in this song'), box);
  details.reload = () => { if (details.open) load(); else box.replaceChildren(); };
  return details;
}
