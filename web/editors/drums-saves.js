// Writing the drum part, one change after the other. Each change says which version of the song it
// was made on, so a second one sent before the first is answered is refused as out of date.

let last = Promise.resolve();

/** Run `fn` when everything asked for before it is over, however that went. One line for the whole
 *  page, so a grid that was closed and opened again also waits. */
export function inTurn(fn) {
  const run = last.then(fn);
  last = run.catch(() => {});
  return run;
}

/** Bars to keep or let go, as fast as they are pressed. `send(bar, ask)` saves one; `kept(bar)` is
 *  what the server has; `changed()` draws; `over(saved)` runs when the line is empty, `saved` true
 *  when anything was written; `failed(err, bars)` names the bars that did not get there. */
export function keepQueue({ send, kept, changed, over, failed }) {
  const wanted = new Map();
  let running = null;

  async function drain() {
    let saved = false;
    try {
      while (wanted.size) {
        const [bar, ask] = wanted.entries().next().value;
        // Pressed twice before its turn: the server already has what is wanted.
        const sent = await inTurn(async () => {
          if (!ask.asPlayed && kept(bar) === ask.keep) return false;
          await send(bar, ask);
          return true;
        });
        saved ||= sent;
        // Pressed again while it was on its way: it stays in line with the newer wish.
        if (wanted.get(bar) === ask) wanted.delete(bar);
        changed();
      }
      return true;
    } catch (err) {
      const bars = [...wanted.keys()];
      wanted.clear();
      changed();
      failed(err, bars);
      return false;
    } finally {
      running = null;
      over(saved);
    }
  }

  return {
    get size() { return wanted.size; },
    /** What was asked for and is not saved yet: `{keep, asPlayed}`, or undefined. */
    wanted: (bar) => wanted.get(bar),
    /** True once everything in line is saved, false when some of it could not be. */
    ask(bar, keep, asPlayed = false) {
      wanted.set(bar, { keep, asPlayed });
      changed();
      running ||= drain();
      return running;
    },
    idle: () => running || Promise.resolve(true),
  };
}
