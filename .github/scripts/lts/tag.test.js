const test = require('node:test');
const assert = require('node:assert/strict');
const { isNewer, regressionVersions, pickCandidate } = require('./tag.js');

const NOW = Date.parse('2026-12-17T00:00:00Z');
const releases = [
  { tag: 'v0.26.0', date: '2026-12-16T00:00:00Z' },
  { tag: 'v0.25.0', date: '2026-12-12T00:00:00Z' },
  { tag: 'v0.24.0', date: '2026-12-10T00:00:00Z' },
  { tag: 'v0.9.0', date: '2026-11-01T00:00:00Z' },
];
const base = { releases, current: null, now: NOW, minAgeDays: 4, blocked: new Set() };

test('isNewer compares numerically', () => {
  assert.equal(isNewer('v0.10.0', 'v0.9.0'), true);
  assert.equal(isNewer('v0.9.0', 'v0.10.0'), false);
  assert.equal(isNewer('v1.0.0', 'v1.0.0'), false);
});

test('picks the newest release at least N days old', () => {
  assert.equal(pickCandidate(base), 'v0.25.0');
});

test('walks back past a release named by a regression issue', () => {
  assert.equal(pickCandidate({ ...base, blocked: new Set(['v0.25.0']) }), 'v0.24.0');
});

test('never moves to a release at or below the current lts', () => {
  assert.equal(pickCandidate({ ...base, current: 'v0.25.0' }), null);
  assert.equal(pickCandidate({ ...base, current: 'v0.24.0' }), 'v0.25.0');
});

test('returns null when no release is old enough', () => {
  assert.equal(pickCandidate({ ...base, minAgeDays: 400 }), null);
});

test('regressionVersions reads versions from titles and bodies', () => {
  const found = regressionVersions([{ title: 'Crash on v0.25.0', body: null }, { title: 'x', body: 'seen in v0.24.1' }]);
  assert.deepEqual([...found].sort(), ['v0.24.1', 'v0.25.0']);
});
