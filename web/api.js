// The one way to the server. Errors arrive as ApiError with `code`, `message` and, for a
// stale write, `author` and `current`. A 401 leaves for the sign-in page and never settles.

export const API = '/api/v1';
export const SIGNIN = '/signin.html';
const RETURN_KEY = 'live.return';

export class ApiError extends Error {
  constructor(status, body, message) {
    super(message || (body && typeof body.message === 'string' && body.message)
      || 'The server could not do that. Try again in a moment.');
    this.name = 'ApiError';
    this.status = status;
    this.body = body || {};
    this.code = this.body.error || (status === 0 ? 'offline' : `http_${status}`);
    this.author = this.body.author || '';
    this.current = this.body.current;
  }
  /** Somebody else was first. Other refusals can be a 409 too, and say so themselves. */
  get conflict() { return this.code === 'conflict'; }
  get offline() { return this.code === 'offline'; }
}

function leaveForSignIn() {
  const loc = globalThis.location;
  if (loc.pathname === SIGNIN) return false;
  // The part after # never reaches the server, so it waits here for the way back.
  try { globalThis.sessionStorage.setItem(RETURN_KEY, loc.hash || ''); } catch { /* private mode */ }
  loc.assign(SIGNIN);
  return true;
}

/** Where the person was when the session ran out; reading it clears it. */
export function takeReturn() {
  try {
    const hash = globalThis.sessionStorage.getItem(RETURN_KEY) || '';
    globalThis.sessionStorage.removeItem(RETURN_KEY);
    return hash.startsWith('#/') ? hash : '';
  } catch { return ''; }
}

/** fetch with the session. Returns the raw Response for any status except 401. */
export async function rawFetch(path, init = {}) {
  let res;
  try {
    res = await globalThis.fetch(path.startsWith(API) ? path : API + path,
      { credentials: 'same-origin', ...init });
  } catch (err) {
    if (err && err.name === 'AbortError') throw err;
    throw new ApiError(0, { error: 'offline' },
      'No connection to the site. Nothing was saved. Check your signal and try again.');
  }
  if (res.status === 401 && leaveForSignIn()) return new Promise(() => {});
  return res;
}

async function bodyOf(res) {
  if (res.status === 204) return null;
  const type = res.headers.get('content-type') || '';
  if (!type.includes('application/json')) return null;
  try { return await res.json(); } catch { return null; }
}

/** `api('/set')`, `api('/songs/a/b/facts', {method: 'PATCH', json: {...}})`. */
export async function api(path, { method = 'GET', json, body, headers = {}, signal } = {}) {
  const init = { method, headers: { ...headers }, signal };
  if (json !== undefined) {
    init.body = JSON.stringify(json);
    init.headers['Content-Type'] = 'application/json';
  } else if (body !== undefined) init.body = body;
  const res = await rawFetch(path, init);
  const parsed = await bodyOf(res);
  if (!res.ok) throw new ApiError(res.status, parsed);
  return parsed;
}

const seg = encodeURIComponent;
export const songPath = (ref) => `/songs/${String(ref).split('/').map(seg).join('/')}`;
export const piecePath = (ref, key, what) => `${songPath(ref)}/pieces/${seg(key)}/${what}`;
export const fileUrl = (ref, path, sha) =>
  `${API}${songPath(ref)}/file?path=${seg(path)}${sha ? `&v=${seg(sha)}` : ''}`;
export const previewUrl = (ref, path, sha, shift = 0) =>
  `${API}${songPath(ref)}/preview?path=${seg(path)}${sha ? `&v=${seg(sha)}` : ''}${shift ? `&shift=${shift}` : ''}`;
