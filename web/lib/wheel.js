// What a turn of the wheel means over a picture of the song, as in Reaper and on the review console:
// ctrl (or command) zooms where the pointer is, alt (or shift) slides along. The wheel alone is
// the page's. A pinch on a trackpad arrives as ctrl and the wheel, so it zooms too.

/** `{zoom: factor}` (over 1 is closer), `{slide: pixels}` or null. `wide`: what is in view, in pixels. */
export function wheelMove(e, wide) {
  const zooms = e.ctrlKey || e.metaKey;
  if (!zooms && !e.altKey && !e.shiftKey) return null;
  const turned = (e.deltaY || e.deltaX) * (e.deltaMode === 1 ? 100 / 3 : 1);
  if (zooms) return { zoom: Math.exp(-turned * 0.004) };
  return { slide: (turned * wide * 15) / 10000 };
}
