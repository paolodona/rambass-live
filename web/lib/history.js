// What changed in a song, and putting an earlier version back.
import { h, fill } from './dom.js';
import { button, act, confirmDialog, problem, toast } from './ui.js';
import { person, when } from './state.js';
import { songPath } from '../api.js';

const SOURCE = { drive: 'from Google Drive', cli: 'from the studio computer', job: 'by the site' };
// Lists the site keeps for itself. They change with the files that are shown here.
const OWN = /^(provenance\.yaml|qa\/(review\.(yaml|md)|drum-levels\.yaml))$/;
// Made from the facts and settings: an old one brought back alone would not fit them.
const MADE = /^midi\/(drums-(quantized|consolidated|restored)|gx100)\.mid$/;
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

/** The facts, the sections, the drum changes and the pedal are one file, so they go back together. */
export function takesBack(later) {
  if (!later.length) return '';
  const all = later.map((v) => [v.note || 'a change', person(v.author)].filter(Boolean).join(', by '));
  return ` This takes back everything saved in the facts, sections, drums and pedal since then: ${all.slice(0, 5).join('; ')}${all.length > 5 ? `; and ${all.length - 5} more` : ''}.`;
}

export function historyPanel(song, ctx) {
  const box = h('div', { class: 'history' });
  const load = async () => {
    fill(box, h('p', { class: 'loading' }, 'Looking up what changed'));
    try { draw(entries(await ctx.api(`${songPath(song.ref)}/history?limit=200`)).filter((v) => !OWN.test(v.path))); } catch (err) {
      fill(box, problem(err), button('Try again', { onclick: load }));
    }
  };
  function draw(items) {
    if (!items.length) { fill(box, h('p', {}, 'No changes yet. Every file saved from now on is listed here.')); return; }
    const newest = new Map();
    fill(box, h('ol', { class: 'plain-list' }, items.map((v) => {
      const current = !newest.has(v.path);
      if (current) newest.set(v.path, v);
      const made = MADE.test(v.path) && newest.get(v.path).source === 'job';
      const later = v.path === 'song.yaml' ? items.slice(0, items.indexOf(v)).filter((x) => x.path === v.path) : [];
      const slot = h('div', { class: 'slot' });
      const what = `${fileTitle(v.path)}${v.removed ? ' was removed' : ''}`;
      const by = [person(v.author), v.note === 'Already there' ? '' : SOURCE[v.source], when(v.created_at)].filter(Boolean).join(', ');
      const canRestore = !current && !made && !v.removed && v.restorable !== false;
      const btn = canRestore && button('Bring back', { 'aria-label': `Bring back ${fileTitle(v.path)} from ${when(v.created_at)}`,
        onclick: async () => {
          const yes = await confirmDialog({ title: 'Bring back this version?', yes: 'Bring back',
            text: `${fileTitle(v.path)} goes back to how it was ${when(v.created_at)}. The version there now stays in this list.${takesBack(later)}` });
          if (!yes) return;
          await act(btn, slot, async () => {
            const done = await ctx.api(`${songPath(song.ref)}/restore`, { method: 'POST', json: { version_id: v.id } });
            toast(done?.remaking?.length ? 'Earlier version is back. The drum part is being made again from it.' : 'Earlier version is back');
            await ctx.refresh();
            await load();
          }, { onReload: async () => { await ctx.refresh(); await load(); } });
        } });
      const state = current && !v.removed ? 'Current' : !current && made ? 'Made from the song facts and settings: bring those back instead' : v.restorable === false && !current ? 'Too big to keep' : '';
      return h('li', { class: 'change' }, h('div', {}, h('strong', {}, what), h('p', { class: 'quiet' }, by),
        v.note && h('p', {}, v.note === 'Already there' ? 'How it was before the first change here' : v.note)), btn || (state && h('span', { class: 'quiet' }, state)), slot);
    })));
  }
  const details = h('details', { class: 'panel', ontoggle: () => { if (details.open && !box.childNodes.length) load(); } },
    h('summary', {}, 'Earlier versions'), box);
  details.reload = () => { if (details.open) load(); else box.replaceChildren(); };
  return details;
}
