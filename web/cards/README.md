# Cards

One file per piece, named after its key in `src/rambass/pieces.py`. The song page draws the frame
(state, next step, Approve, "I'm on it", comments). The card draws what is inside it.

```js
export function render(el, piece, song, ctx) {}      // required: fill el
export function action(piece, song, ctx) {}          // optional: {label, run(el)} or null
export const makes = true;                          // optional: it can be made here, so "Upload" does not lead
```

* `ctx.api(path, {method, json, body})`, `ctx.me`, `await ctx.refresh()`, `ctx.drafts`, `ctx.redraw(key)`
  (that card again, from the song as it is now: never `render` with a `song` you kept).
* `action` is the one obvious button on the card. Without it a card that is not finished offers
  "I'm on it". `run` receives the same `el`.
* `render` runs again only when something the cards show has changed (`cardSignature` in
  `screens/song.js`). Comments and claims never disturb a card. Keep unsaved work in `ctx.drafts`,
  so a refresh gives it back, and clear it once saved.
* Make elements with `h()` from `lib/dom.js`. Never build markup from strings.
* A stale save is `err.conflict`; `problem(err, {onReload: ctx.refresh})` words it.
* Cards do not import each other. Shared views are in `lib/outputs.js`.
* Show bars with `rulerBar()`, store musical bars.
