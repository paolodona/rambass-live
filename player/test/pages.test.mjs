import test from 'node:test';
import assert from 'node:assert/strict';
import { PAGES, badges, firstStop, pageOf } from '../lib/pages.js';

const say = (level, where) => ({ level, where, text: 'x' });

test('every place ready() speaks of has a screen, so no warning is hidden', () => {
  const screens = PAGES.map(([id]) => id);
  for (const where of ['show', 'songs', 'sound', 'screens', 'pedal', 'computer', 'facts', 'programs']) assert.ok(screens.includes(pageOf(where)), where);
});
test('the menu counts what stops the show, and only without that what is to look at', () => {
  const got = badges([say('stop', 'sound'), say('stop', 'pedal'), say('look', 'screens'), say('look', 'songs'), say('look', 'songs')]);
  assert.deepEqual(got, { setup: { level: 'stop', n: 2 }, songs: { level: 'look', n: 2 } });
});
test('the header leads to the first screen of the menu with something to put right', () => {
  assert.equal(firstStop([say('stop', 'computer'), say('look', 'songs'), say('stop', 'sound')]), 'setup');
  assert.equal(firstStop([say('look', 'songs')]), null);
});
