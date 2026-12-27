// Which screen is the wall and which the teleprompter. Pure.
// A screen is {id, label, width, height}. Windows gives new ids after a cable was out, so a screen
// is known by its name and size too.

const like = (a, b) => a && b && a.label === b.label && a.width === b.width && a.height === b.height;
export const describe = (d) => ({ id: d.id, label: d.label || '', width: d.size.width, height: d.size.height });

/** `{wall, prompter}`: a screen, or null: that window stays hidden. A picture never moves on to the
 *  other one's screen: an unplugged wall must not cover the words. */
export function assign(screens, wanted = {}, primary = null) {
  const free = [...screens]; const out = { wall: null, prompter: null };
  const take = (role, find) => {
    if (out[role]) return;
    const i = free.findIndex(find);
    if (i >= 0) [out[role]] = free.splice(i, 1);
  };
  const roles = ['prompter', 'wall'];
  for (const r of roles) if (wanted[r]) take(r, (d) => d.id === wanted[r].id && like(d, wanted[r]));
  for (const r of roles) if (wanted[r]) take(r, (d) => like(d, wanted[r]));
  const open = roles.filter((r) => !out[r]);
  if (screens.length === 1) {
    // One screen and nobody said whose it is, or it was changed: words before pictures.
    if (open.length === 2) take('prompter', () => true);
    return out;
  }
  if (!out.prompter && free.some((d) => d.id === primary)) take('prompter', (d) => d.id === primary);
  for (const r of open) take(r, () => true);
  return out;
}
