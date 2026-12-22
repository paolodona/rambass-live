// '#/song/<album>/<folder>?piece=lyrics' and friends. Pure.
export function parseRoute(hash) {
  const [path, query = ''] = String(hash || '').replace(/^#/, '').split('?');
  let parts;
  try { parts = path.split('/').filter(Boolean).map(decodeURIComponent); } catch { return { name: 'lost' }; }
  if (!parts.length) return { name: 'set' };
  if (parts[0] === 'song' && parts.length === 3) {
    return { name: 'song', ref: `${parts[1]}/${parts[2]}`,
      piece: new URLSearchParams(query).get('piece') || '' };
  }
  if (['show', 'drive'].includes(parts[0]) && parts.length === 1) return { name: parts[0] };
  return { name: 'lost' };
}
export const songHref = (ref, piece = '') =>
  `#/song/${String(ref).split('/').map(encodeURIComponent).join('/')}${piece ? `?piece=${encodeURIComponent(piece)}` : ''}`;
