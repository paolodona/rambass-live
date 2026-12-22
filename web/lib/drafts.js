// Typed text that has not been saved. It outlives a re-render, a reload of the song and a
// closed tab, so "someone else saved first" never costs anybody their words.
const PREFIX = 'live.draft.';
const memory = new Map();
const store = () => { try { return globalThis.localStorage || null; } catch { return null; } };

export const drafts = {
  get(key) {
    if (memory.has(key)) return memory.get(key);
    try { return JSON.parse(store()?.getItem(PREFIX + key) ?? 'null') ?? undefined; } catch { return undefined; }
  },
  set(key, value) {
    memory.set(key, value);
    try { store()?.setItem(PREFIX + key, JSON.stringify(value)); } catch { /* memory still has it */ }
  },
  clear(key) {
    memory.delete(key);
    try { store()?.removeItem(PREFIX + key); } catch { /* nothing stored */ }
  },
};
