// How a line arrives. Each answers, for one word: where it is off its place, turned, sized.
import { settle, clamp, rnd, TAU, W } from './draw.js';

export const ENTRANCES = {
  slide: ({ age, i }) => ({ dx: (i % 2 ? 1 : -1) * (1 - settle(age / 0.35)) * W }),
  pop: ({ age, k }) => ({ scale: settle((age - k * 0.07) / 0.25) }),
  drop: ({ age, k }) => ({ dy: -(1 - settle((age - k * 0.06) / 0.3)) * 500 }),
  rise: ({ age, k }) => ({ dy: (1 - settle((age - k * 0.05) / 0.4)) * 420, alpha: clamp(age / 0.3) }),
  twist: ({ age, k, beat }) => ({ rot: (1 - settle(age / 0.5)) * -0.5 + Math.sin(beat * Math.PI + k * 0.6) * 0.025, scale: settle((age - k * 0.08) / 0.35) }),
  slam: ({ age }) => ({ scale: 1 + 2 * (1 - clamp(age / 0.18)) }),
  fade: ({ age, k }) => ({ alpha: clamp((age - k * 0.08) / 0.5), dy: (1 - clamp(age / 0.8)) * 20 }),
  type: ({ age, k }) => ({ alpha: age * 9 > k ? 1 : 0 }),
  wave: ({ age, k, beat }) => ({ dy: Math.sin(beat * Math.PI + k * 0.8) * 22, alpha: clamp((age - k * 0.06) / 0.2) }),
  jitter: ({ age, k, t }) => ({ dx: (rnd(Math.floor(t * 24) + k) - 0.5) * 14, dy: (rnd(Math.floor(t * 24) + k + 7) - 0.5) * 14, scale: settle(age / 0.15) }),
  spin: ({ age, k }) => ({ rot: (1 - settle((age - k * 0.06) / 0.35)) * TAU / 3, scale: settle((age - k * 0.06) / 0.35) }),
};
