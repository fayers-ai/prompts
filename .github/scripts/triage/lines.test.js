const test = require('node:test');
const assert = require('node:assert/strict');
const { checkLines } = require('./lines.js');

const issues = [1, 2, 3].map((n) => ({ ref: `org/a#${n}`, title: `t${n}` }));

test('a full list is returned as it is', () => {
  const out = '- org/a#1 a\n- org/a#2 b\n- org/a#3 c';
  assert.equal(checkLines(out, issues, 'Model output'), out);
});

test('left out issues are listed as ungrouped with their titles', () => {
  const warn = console.warn;
  const warnings = [];
  console.warn = (m) => warnings.push(m);
  try {
    const out = checkLines('- org/a#1 a', issues, 'Model output');
    assert.match(out, /^- org\/a#1 a\n\n## Ungrouped\n- org\/a#2 t2\n- org\/a#3 t3$/);
    assert.match(warnings.join(), /org\/a#2, org\/a#3/);
  } finally {
    console.warn = warn;
  }
});

test('invented or no issue lines throw', () => {
  for (const out of ['', 'All: org/a#1', '- org/a#1 a\n- org/a#2 b\n- org/a#3 c\n- org/a#9 d', '- org/a#1 a\n- org/a#9 d']) {
    assert.throws(() => checkLines(out, issues, 'Model output'), /Model output has wrong issue lines/);
  }
});

test('a repeated issue line is dropped with a warning', () => {
  const warn = console.warn;
  console.warn = () => {};
  try {
    const out = checkLines('## G1\n- org/a#1 a\n- org/a#2 b\n## G2\n- org/a#1 again\n- org/a#3 c', issues, 'Model output');
    assert.equal(out, '## G1\n- org/a#1 a\n- org/a#2 b\n## G2\n- org/a#3 c');
  } finally {
    console.warn = warn;
  }
});

test('output that leaves out most issue lines throws', () => {
  const many = Array.from({ length: 30 }, (_, n) => ({ ref: `org/a#${n}`, title: `t${n}` }));
  const out = many.slice(0, 10).map((i) => `- ${i.ref} x`).join('\n');
  assert.throws(() => checkLines(out, many, 'Model output'), /wrong issue lines/);
});
