// Google Drive: is it copying, does anything need a person, and what arrived in the Inbox.
// Everybody may look and settle a file; connecting it is the admin's.
import { h, fill, keepFocus } from '../lib/dom.js';
import { button, act, toast, confirmDialog, mark } from '../lib/ui.js';
import { api, ApiError } from '../api.js';
import { songHref } from '../lib/route.js';
import { person, plural, when, list } from '../lib/state.js';

export const FOLDERS = {
  source: 'Original recording', stems: 'Separated instruments', midi: 'MIDI', render: 'Backing track or count-in',
  video: 'Video or picture', practice: 'Practice track', reaper: 'Reaper project', lyrics: 'Lyrics',
};
const COUNTS = { synced: 'copied', waiting: 'waiting', failed: 'failed', conflict: 'changed in both places', missing: 'gone from Drive' };
const INBOX = { new: 'New', copying: 'Copying', done: 'Added to the song', failed: 'Did not work' };
export const CAME_BACK = {
  connected: 'Google Drive is connected',
  access_denied: 'Google Drive was not connected: permission was not given',
  expired: 'That took too long. Press Connect Google Drive again.',
  no_scope: 'Google Drive was not connected. Connect again and leave the box for Drive files ticked.',
  no_refresh: 'Google did not give lasting access. Connect again.',
  wrong_account: 'That is a different Google account from the one connected before. Nothing was changed.',
  api_off: 'The Google Drive API is switched off in the Google project. Switch it on there, then connect again.',
  google: 'Google did not answer as expected. Try again in a few minutes.',
  admin_only: 'Only the admin can connect Google Drive.',
};

export function guessFolder(name) {
  const ext = String(name).split('.').pop().toLowerCase();
  if (['mid', 'midi'].includes(ext)) return 'midi';
  if (['srt', 'vtt', 'lrc', 'txt', 'md'].includes(ext)) return 'lyrics';
  if (['mp4', 'mov', 'webm', 'mkv', 'png', 'jpg', 'jpeg', 'webp'].includes(ext)) return 'video';
  return ext === 'rpp' ? 'reaper' : '';
}

let setupOpen = null;   // what somebody chose, for as long as the site is open

export async function driveScreen(root, route, app) {
  let [drive, inbox, set] = await load();
  const boxes = Object.fromEntries(['head', 'attention', 'inbox', 'admin'].map((k) => [k, h('section', { class: `drive-${k}` })]));
  fill(root, Object.values(boxes));
  let report = null;

  async function load() {
    const [d, i, s] = await Promise.all([api('/drive'), api('/drive/inbox').catch(() => null), api('/set')]);
    return [d, i, s];
  }
  async function refresh() {
    [drive, inbox, set] = await load();
    if (app.current(route)) draw();
  }
  const songs = () => [...(set.order || []), ...(set.excluded || [])];
  const titleOf = (ref) => songs().find((s) => s.ref === ref)?.title || ref;
  /** A button that posts, says so, and looks again. */
  const does = (label, fn, said, props = {}) => {
    const slot = h('div', { class: 'slot' });
    const btn = button(label, { ...props, onclick: () => act(btn, slot, async () => {
      if (await fn() === false) return;
      if (said) toast(said);
      await refresh();
    }, { onReload: refresh }) });
    return h('div', { class: 'does' }, btn, slot);
  };

  function drawHead() {
    const c = drive.counts || {};
    const told = Object.keys(COUNTS).filter((k) => c[k] > 0).map((k) => `${c[k]} ${COUNTS[k]}`);
    fill(boxes.head, h('h1', { tabindex: -1 }, drive.headline || 'Google Drive'), drive.detail && h('p', { class: 'lead' }, drive.detail),
      told.length > 0 && h('p', {}, `Files: ${told.join(', ')}.`),
      drive.last_checked_at && h('p', { class: 'quiet' }, `Last checked ${when(drive.last_checked_at)}.`),
      list(drive.problems).map((p) => h('p', { class: 'notice bad' }, p.message)),
      h('div', { class: 'buttons' },
        !['off', 'setup'].includes(drive.state) && does('Check Drive now', () => api('/drive/check', { method: 'POST' }), 'Checking Drive', { 'data-focus': 'check' }),
        /^https:\/\/drive\.google\.com\//.test(drive.folder_url || '') && h('a', { class: 'btn', href: drive.folder_url, target: '_blank', rel: 'noopener' }, 'Open the folder in Drive')));
  }

  function drawAttention() {
    const items = drive.attention || [];
    const skipped = drive.skipped || [];
    boxes.attention.hidden = !items.length && !skipped.length;
    fill(boxes.attention, items.length > 0 && [h('h2', {}, 'Needs a decision'), h('ul', { class: 'plain-list' }, items.map((f) => h('li', { class: 'change' },
      h('div', {}, h('strong', {}, f.name || f.path), h('p', { class: 'quiet' }, f.ref && h('a', { href: songHref(f.ref) }, titleOf(f.ref))), h('p', {}, f.message)),
      h('div', { class: 'buttons' }, (f.actions || []).map((a) => does(a.label, () => api(`/drive/files/${encodeURIComponent(f.id)}/resolve`, { method: 'POST', json: { action: a.action } }),
        'Working on it', { 'aria-label': `${a.label}: ${f.name || f.path}`, 'data-focus': `fix-${f.id}-${a.action}` }))))))],
    skipped.length > 0 && h('details', { class: 'panel' }, h('summary', {}, `${plural(skipped.length, 'file')} left alone`),
      h('ul', { class: 'plain-list' }, skipped.map((s) => h('li', {}, h('strong', {}, s.name), h('p', { class: 'quiet' }, [s.where, s.message].filter(Boolean).join('. ')))))));
  }

  function drawInbox() {
    const files = inbox?.files || [];
    boxes.inbox.hidden = ['off', 'setup'].includes(drive.state) && !files.length;
    fill(boxes.inbox, h('h2', {}, 'Inbox'),
      inbox === null ? h('p', { class: 'notice bad' }, 'The Inbox could not be opened. Load the page again.')
        : !files.length ? h('p', {}, 'Empty. Drop a file into Inbox in the Drive folder and say here which song it belongs to.')
          : h('ul', { class: 'plain-list' }, files.map((f) => {
            const what = [f.author && `From ${person(f.author)}`, f.modified_at && when(f.modified_at), INBOX[f.state] || f.state].filter(Boolean).join(', ');
            const head = h('div', {}, h('strong', {}, f.name), h('p', { class: 'quiet' }, what), f.message && h('p', {}, f.message),
              f.state === 'done' && f.ref && h('a', { href: songHref(f.ref) }, `Open ${titleOf(f.ref)}`));
            if (!['new', 'failed'].includes(f.state)) return h('li', { class: 'change' }, head);
            const guess = guessFolder(f.name);
            const song = h('select', { 'data-focus': `song-${f.id}` }, h('option', { value: '' }, 'Choose a song'), songs().map((s) => h('option', { value: s.ref, selected: s.ref === f.ref }, s.title)));
            const folder = h('select', { 'data-focus': `folder-${f.id}` }, h('option', { value: '' }, 'Choose what it is'), Object.entries(FOLDERS).map(([k, v]) => h('option', { value: k, selected: k === guess }, v)));
            return h('li', { class: 'change' }, head, h('div', { class: 'assign' }, h('label', {}, 'Song', song), h('label', {}, 'What it is', folder),
              does('Add to the song', async () => {
                if (!song.value || !folder.value) { (song.value ? folder : song).focus(); throw new ApiError(400, null, 'Choose the song and what the file is first.'); }
                await api(`/drive/inbox/${encodeURIComponent(f.id)}/assign`, { method: 'POST', json: { ref: song.value, folder: folder.value } });
              }, 'Adding it to the song', { 'aria-label': `Add ${f.name} to the song`, 'data-focus': `assign-${f.id}` })));
          })));
  }

  function drawAdmin() {
    const admin = app.me.is_admin && drive.is_admin !== false;
    boxes.admin.hidden = !admin;
    if (!admin) return;
    const connected = Boolean(drive.account);
    const file = h('input', { type: 'file', accept: '.json,application/json', id: 'drive-key', 'data-focus': 'drive-key' });
    const phase = (name, label) => does(label, async () => {
      report = await api('/drive/selftest', { method: 'POST', json: { phase: name } });
    }, null, { 'data-focus': `test-${name}` });
    const left = (drive.steps || []).filter((s) => !s.done).length;
    // Done once: folded away from then on, unless something asks for it.
    const setup = h('details', { class: 'panel', open: setupOpen ?? (['off', 'setup'].includes(drive.state) || Boolean(report)), ontoggle: () => { setupOpen = setup.open; } },
      h('summary', { 'data-focus': 'setup' }, `Setting up Drive${left ? `, ${plural(left, 'step')} left` : ''}`),
      h('ul', { class: 'plain-list checks' }, (drive.steps || []).map((s) => check(s.title, s.done, s.help))),
      h('h3', {}, 'Account that writes to Drive'),
      h('p', {}, connected ? `Connected as ${drive.account}.` : 'The site makes its folder in the Drive of the account you choose here.'),
      drive.free_bytes > 0 && h('p', { class: 'quiet' }, `${(drive.free_bytes / 1e9).toFixed(1)} GB free in that account.`),
      h('div', { class: 'buttons' },
        does(connected ? 'Connect again' : 'Connect Google Drive', async () => {
          const { url } = await api('/drive/connect', { method: 'POST' });
          if (!/^https:\/\/accounts\.google\.com\//.test(url)) throw new ApiError(502, null, 'The site gave a sign-in address that is not Google. Do not continue.');
          location.assign(url);
          return false;
        }, null, { class: connected ? '' : 'primary', 'data-focus': 'connect' }),
        connected && does('Disconnect', async () => {
          if (!await confirmDialog({ title: 'Disconnect Google Drive?', text: 'New files stop going to Drive. Nothing in Drive is changed or deleted.', yes: 'Disconnect' })) return false;
          await api('/drive/disconnect', { method: 'POST' });
          return true;
        }, 'Drive is disconnected', { 'data-focus': 'disconnect' })),
      h('h3', {}, 'Reader that sees what people add'),
      h('p', {}, drive.reader_email ? `${drive.reader_email} reads the folder.` : 'Upload the key file of the service account. It is kept on the server and never shown again.'),
      h('label', { for: 'drive-key', class: 'file-label' }, drive.reader_email ? 'Replace the key file' : 'Key file (.json)', file),
      h('div', { class: 'buttons' },
        does('Upload key', async () => {
          const chosen = file.files[0];
          if (!chosen) { file.focus(); throw new ApiError(400, null, 'Choose the key file first.'); }
          await api('/drive/service-account', { method: 'PUT', json: { key: await chosen.text() } });
        }, 'Key uploaded', { 'data-focus': 'key-up' }),
        connected && drive.reader_email && does('Let the reader see the folder', () => api('/drive/share', { method: 'POST' }), 'The reader can see the folder', { 'data-focus': 'share' }),
        drive.reader_email && does('Remove key', async () => {
          if (!await confirmDialog({ title: 'Remove the key?', text: 'The site stops noticing files people add in Drive until you upload a key again.', yes: 'Remove key' })) return false;
          await api('/drive/service-account', { method: 'DELETE' });
          return true;
        }, 'Key removed', { 'data-focus': 'key-off' })),
      h('h3', {}, 'Test it'),
      h('p', {}, 'Puts test files in Drive and says what to do there.'),
      h('div', { class: 'buttons' }, phase('start', 'Start the test'), phase('check', 'Check the result'), phase('clean', 'Clean up')),
      report && h('div', { class: 'report', role: 'status' }, h('p', {}, h('strong', {}, report.ok ? 'All good so far.' : 'Something is not working yet.')),
        h('ul', { class: 'plain-list checks' }, (report.steps || []).map((s) => check(s.title, s.ok, s.detail))),
        list(report.todo).length > 0 && [h('p', {}, h('strong', {}, 'Now do this')), h('ol', {}, report.todo.map((t) => h('li', {}, t)))]),
      h('h3', {}, 'The studio computer'),
      h('p', {}, 'It needs a token to copy songs to and from this site.'),
      h('div', { class: 'buttons' }, h('a', { class: 'btn', href: '/tokens.html' }, 'Computer access')));
    fill(boxes.admin, setup);
  }
  const check = (title, ok, help) => h('li', { class: `s-${ok ? 'approved' : 'missing'}` }, mark(ok ? 'approved' : 'missing'),
    h('div', {}, h('strong', {}, title), h('span', { class: 'check-word' }, ok ? 'Done' : 'Not yet'), help && h('p', { class: 'quiet' }, help)));

  const draw = () => keepFocus(root, () => { drawHead(); drawAttention(); drawInbox(); drawAdmin(); });
  draw();
  return { title: 'Google Drive', refresh };
}
