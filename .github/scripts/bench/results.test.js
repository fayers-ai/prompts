const test = require('node:test');
const assert = require('node:assert/strict');
const { findProblem } = require('./results.js');

const scenario = ['src/llm_prompts/benchmark/scenarios/a.py'];

test('a PR without scenario changes is not affected', () => {
  assert.equal(findProblem(['README.md'], '## What\n\nx'), null);
});

test('a scenario change without results is blocked', () => {
  assert.match(findProblem(scenario, '## What\n\nx'), /Benchmark results/);
});

test('an empty or comment-only results section is blocked', () => {
  assert.ok(findProblem(scenario, '## Benchmark results\n\n<!-- run -->\n\n## Why\n\ny'));
});

test('a filled results section clears the block', () => {
  assert.equal(findProblem(scenario, '## What\n\nx\n\n## Benchmark results\n\n3/3 passed'), null);
});
