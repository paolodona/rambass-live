import { measure } from '/lib/loudness.js';
self.onmessage = (e) => self.postMessage(measure(e.data.channels, e.data.rate));
