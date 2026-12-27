// The footswitch: which message is it, and what did the foot mean. Pure.
//
// Waiting:  a tap starts the song; held, it goes back to the song before.
// Playing:  a tap does nothing; held, the song fades out.

export const HOLD_MS = 1500;

/** A MIDI message as `{key, down}`, or null for one that is no switch. `key` names the switch. */
export function read(bytes) {
  const [status, number = 0, value = 0] = bytes; const channel = (status & 15) + 1;
  switch (status & 0xf0) {
    case 0xb0: return { key: `cc ${number} ch ${channel}`, down: value >= 64 };
    case 0x90: return { key: `note ${number} ch ${channel}`, down: value > 0 };
    case 0x80: return { key: `note ${number} ch ${channel}`, down: false };
    case 0xc0: return { key: `program ${number} ch ${channel}`, down: true, once: true };
    default: return null;
  }
}

/** `learned`: {key, release}. `release` false is a switch that only says when it goes down, so it
 *  cannot be held. `feed` and `tick` answer 'tap', 'hold' or null; give them the time in ms. */
export function footswitch(learned) {
  let since = null; let held = false;
  return {
    feed(bytes, now) {
      const m = read(bytes);
      if (!m || m.key !== learned?.key) return null;
      if (!learned.release) return m.down || m.once ? 'tap' : null;
      if (m.down) { if (since === null) { since = now; held = false; } return null; }
      const was = since; since = null;
      if (was === null || held) return null;
      return now - was >= HOLD_MS ? 'hold' : 'tap';
    },
    /** While the foot is down the answer comes as soon as it is a hold, not when it lets go. */
    tick(now) {
      if (since === null || held || now - since < HOLD_MS) return null;
      held = true; return 'hold';
    },
  };
}

/** Learning: messages with their times while somebody presses once and lets go. null: not yet. */
export function learn(messages) {
  const read_ = messages.map((m) => ({ ...read(m.bytes), at: m.at })).filter((m) => m.key);
  const down = read_.find((m) => m.down);
  if (!down) return null;
  return { key: down.key, release: read_.some((m) => m.key === down.key && !m.down && m.at >= down.at) };
}

export const meaning = (gesture, phase) => (gesture === 'tap' ? 'go' : gesture === 'hold' ? (phase === 'playing' ? 'stop' : 'back') : null);
