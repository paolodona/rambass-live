// Nothing to look at: the band says when a song has been played through with everything on.
export function render(el) { el.replaceChildren(); }

export function action(piece, song, ctx) {
  return piece.state === 'missing' ? { label: 'We have rehearsed it', run: () => ctx.approve(piece) } : null;
}
