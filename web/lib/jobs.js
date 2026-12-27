// A button for something the site makes: start it, follow it, stop it, and say in words how it
// went. One poll per song feeds every button of that song on the page.
//
//   const job = jobWidget({ ref, kind: 'count_in', label: 'Make the count-in', ctx });
//   el.append(job.el);
//
// * `label` is the button; `again` the button once there is a result (default: "Make it again").
// * `params` is an object, or a function called at the moment of starting. It may return null to
//   not start (it asked something and the answer was no), and may be async.
// * `onDone(job)` runs once when a job that was open on this page finishes well. Without it the
//   page refreshes itself (`ctx.refresh()`).
// * `primary: false` for a plain button.
// * `job.start()` starts it from elsewhere, `job.destroy()` stops listening. Leaving the page is
//   enough otherwise.
import { api, songPath } from '../api.js';
import { h, fill, keepFocus } from './dom.js';
import { act, button, problem } from './ui.js';
import { when } from './state.js';

const OPEN = ['waiting', 'running'];
export const isOpen = (job) => Boolean(job) && OPEN.includes(job.state);
/** How long until the next look, in ms; 0 when there is nothing to wait for. */
export function patience(data) {
  const open = (data?.jobs || []).filter(isOpen);
  if (!open.length) return 0;
  return open.some((j) => j.where === 'server') ? 1500 : 5000;
}

/** What to say about a job, without how far it is: that is the bar's. */
export function sentence(job, worker, now = Date.now()) {
  if (!job) return '';
  if (job.state === 'waiting' && job.where === 'worker') {
    if (worker?.online) return "Waiting for Paolo's computer. It does one thing at a time.";
    const seen = worker?.last_seen ? ` It was last on ${when(worker.last_seen, now)}.` : '';
    return `Paolo's computer is off, so this waits. It starts by itself when the computer is on.${seen}`;
  }
  if (job.state === 'waiting') return 'Waiting for its turn.';
  if (job.state === 'running') return job.message || 'Making it now.';
  if (job.state === 'cancelled') return 'Stopped. Nothing was changed.';
  return job.message;
}

// ── one poll per song ──────────────────────────────────────────────────
const rooms = new Map();

/** Follow the jobs of a song: `fn({jobs, kinds, worker} | null, error | null)`. Returns
 *  `{stop, look}`; `look()` asks again now. */
export function watchJobs(ref, fn, alive = () => true) {
  let room = rooms.get(ref);
  if (!room) { room = { ref, all: new Set(), data: null, timer: 0, asking: null }; rooms.set(ref, room); }
  const one = { fn, alive };
  room.all.add(one);
  if (room.data) queueMicrotask(() => room.all.has(one) && fn(room.data, null));
  ask(room);
  return {
    look: () => ask(room, true),
    stop: () => { room.all.delete(one); if (!room.all.size) close(room); },
  };
}

function close(room) { clearTimeout(room.timer); if (rooms.get(room.ref) === room) rooms.delete(room.ref); }

async function ask(room, fresh = false) {
  if (room.asking) {
    await room.asking;
    if (!fresh) return;
  }
  clearTimeout(room.timer);
  let error = null;
  room.asking = api(`${songPath(room.ref)}/jobs`).then((data) => { room.data = data; }, (err) => { error = err; });
  await room.asking;
  room.asking = null;
  for (const one of [...room.all]) {
    if (one.alive()) one.fn(error ? null : room.data, error); else room.all.delete(one);
  }
  if (!room.all.size) { close(room); return; }
  // A lost connection does not stop the work, so keep looking.
  const next = error ? 5000 : patience(room.data);
  if (next) plan(room, next);
}

function plan(room, ms) {
  clearTimeout(room.timer);
  room.timer = setTimeout(() => {
    if (document.hidden) plan(room, ms); else ask(room);
  }, ms);
  room.timer.unref?.();      // in the node tests a look that is due does not keep the run alive
}

// ── the widget ─────────────────────────────────────────────────────────
export function jobWidget({ ref, kind, label, again = 'Make it again', ctx, params = {}, onDone, primary = true, quietDone = false }) {
  const el = h('div', { class: 'making' });
  const slot = h('div', { class: 'slot' });
  const said = h('p', { class: 'job-said', role: 'status' });
  const body = h('div', { class: 'job-body' });
  el.append(said, body, slot);
  let job = null; let offer = null; let worker = null; let offline = false; let drawn = ''; let bar = null;
  let attached = false; const born = Date.now();
  const alive = () => {
    if (el.isConnected) attached = true;
    return el.isConnected || (!attached && Date.now() - born < 30000);
  };

  async function start(btn) {
    const go = async () => {
      const given = typeof params === 'function' ? await params() : params;
      if (given === null) return;
      take(await api(`${songPath(ref)}/jobs`, { method: 'POST', json: { kind, params: given || {} } }));
      paint();
      room.look();
    };
    return act(btn || h('button'), slot, go);
  }

  function take(next) {
    const finished = isOpen(job) && next && next.id === job.id && next.state === 'done';
    job = next;
    if (finished) (onDone || (() => ctx?.refresh?.()))(job);
  }

  function paint() {
    // Only a change of words is announced; the bar moves without a rebuild.
    const who = offer?.worker || worker;       // some work has a listener of its own on the server
    const text = offline ? 'No connection to the site. The work goes on without you.'
      : quietDone && job?.state === 'done' ? ''
        : job?.state === 'waiting' && offer && !offer.can ? `This waits. ${offer.why}`
          : isOpen(job) || !offer || offer.can ? sentence(job, who) : offer.why;
    if (said.textContent !== text) said.textContent = text;
    said.className = `job-said${job?.state === 'failed' && offer?.can ? ' bad' : ''}`;
    const key = JSON.stringify([job?.id, job?.state, offer?.can]);
    if (key !== drawn) {
      drawn = key;
      keepFocus(el, () => fill(body, isOpen(job) ? going() : offer?.can && startButton()));
    }
    if (bar && job?.state === 'running') {
      const percent = Math.round((job.progress || 0) * 100);
      if (percent) bar.setAttribute('value', percent); else bar.removeAttribute('value');
      bar.setAttribute('aria-valuetext', percent ? `${percent} percent` : 'Just started');
    }
  }

  function startButton() {
    bar = null;
    const text = job?.state === 'failed' ? 'Try again' : job?.state === 'done' ? again : label;
    const btn = button(text, { class: primary ? 'primary' : '', 'data-focus': `job-${kind}`, onclick: () => start(btn) });
    return btn;
  }

  function going() {
    bar = job.state === 'running' ? h('progress', { max: 100, 'aria-label': offer?.title || label }) : null;
    const stop = button('Stop', { class: 'small', 'data-focus': `job-${kind}`,
      'aria-label': `Stop: ${offer?.title || label}`,
      onclick: () => act(stop, slot, async () => {
        take(await api(`/jobs/${encodeURIComponent(job.id)}`, { method: 'DELETE' }));
        paint();
      }) });
    return [bar, stop];
  }

  const room = watchJobs(ref, (data, error) => {
    if (error) {
      offline = error.offline;
      if (!offline && !offer) slot.replaceChildren(problem(error));
    } else {
      offline = false;
      offer = data.kinds[kind] || { can: false, why: 'The site cannot make this yet.' };
      worker = data.worker;
      take(data.jobs.find((j) => j.kind === kind) || null);
    }
    paint();
  }, alive);
  return { el, start: () => start(), destroy: room.stop };
}
