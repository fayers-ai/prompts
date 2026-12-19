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

test('invented, repeated or no issue lines throw', () => {
  for (const out of ['', 'All: org/a#1', '- org/a#1 a\n- org/a#1 b\n- org/a#2 c\n- org/a#3 d', '- org/a#1 a\n- org/a#2 b\n- org/a#3 c\n- org/a#9 d', '- org/a#1 a\n- org/a#9 d']) {
    assert.throws(() => checkLines(out, issues, 'Model output'), /Model output has wrong issue lines/);
  }
});
