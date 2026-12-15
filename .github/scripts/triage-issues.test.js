const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { buildBatches, listRepos, main, triage, MAX_REQUESTS } = require('./triage-issues.js');

const issues = [1, 2, 3].map((number) => ({ number, title: `Issue ${number}`, body: 'text', labels: [] }));
const echo = (_model, prompt) => [...prompt.matchAll(/^(?:- )?#(\d+) /gm)].map((m) => `- #${m[1]} ok`).join('\n');

test('one request covers all issues that fit in a batch', () => {
  const calls = [];
  const result = triage(issues, ['a'], (model, prompt) => (calls.push(model), echo(model, prompt)));
  assert.equal(calls.length, 1);
  assert.equal(result.model, 'a');
  for (const n of [1, 2, 3]) assert.match(result.summary, new RegExp(`#${n} `));
});

test('large issue sets split into batches plus one merge request', () => {
  const big = [1, 2, 3].map((number) => ({ number, title: 't', body: 'x'.repeat(1200), labels: [] }));
  const many = Array.from({ length: 90 }, (_, i) => ({ ...big[0], number: i + 1 }));
  assert.ok(buildBatches(many).length > 1);
  let calls = 0;
  triage(many, ['a'], (model, prompt) => (calls += 1, echo(model, prompt)));
  assert.equal(calls, buildBatches(many).length + 1);
});

test('falls back to the next model after an error', () => {
  const result = triage(issues, ['a', 'b'], (model, prompt) => {
    if (model === 'a') throw new Error('rate limited');
    return echo(model, prompt);
  });
  assert.equal(result.model, 'b');
});

test('an output that drops, repeats or invents an issue is rejected, never returned', () => {
  for (const out of ['- #1 only', 'All: #1 #2 #3', '- #1 a\n- #1 b\n- #2 c\n- #3 d', '- #1 a\n- #2 b\n- #3 c\n- #999 d']) {
    assert.throws(() => triage(issues, ['a', 'b'], () => out), /No model gave a full summary/);
  }
});

test('all models failing throws', () => {
  assert.throws(() => triage(issues, ['a', 'b'], () => { throw new Error('model removed'); }), /model removed/);
});

test('a run never sends more than the free 20 requests per minute', () => {
  let calls = 0;
  assert.throws(() => triage(issues, Array(30).fill('a'), () => { calls += 1; return ''; }));
  assert.ok(calls <= 20);
});

// Puts fake gh and pi programs first on PATH. Returns the gh call log path.
function fakeTools(t, ghCases, piOutput) {
  const bin = fs.mkdtempSync(path.join(os.tmpdir(), 'triage-test-'));
  const log = path.join(bin, 'gh.log');
  fs.writeFileSync(path.join(bin, 'gh'), `#!/bin/sh\necho "$*" >> '${log}'\ncase "$*" in\n${ghCases}\nesac\n`, { mode: 0o755 });
  fs.writeFileSync(path.join(bin, 'pi'), `#!/bin/sh\ncat >/dev/null\ncat <<'EOF'\n${piOutput}\nEOF\n`, { mode: 0o755 });
  const oldPath = process.env.PATH;
  process.env.PATH = `${bin}:${oldPath}`;
  t.after(() => {
    process.env.PATH = oldPath;
    fs.rmSync(bin, { recursive: true });
  });
  return log;
}

const repoEnv = () => ({ ...process.env, GITHUB_REPOSITORY: 'org/a', TRIAGE_MODEL: 'm' });

test('a failed pin fails the run and keeps the summary issue for the next run to pin', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[{"number":9,"title":"Daily issue triage summary"}]' ;;
  api*) echo org/a ;;
  *--limit*) echo '[{"number":1,"title":"a","body":"","labels":[]}]' ;;
  *pin*) exit 1 ;;`, '- org/a#1 a: ok');
  assert.throws(() => main(repoEnv()), /issue pin 9/);
  const calls = fs.readFileSync(log, 'utf8');
  assert.match(calls, /^issue edit 9 /m);
  assert.match(calls, /^issue pin 9$/m);
  assert.doesNotMatch(calls, /close/);
});

test('repos are listed from the org at run time, without archived repos or repos without issues', (t) => {
  const log = fakeTools(t, 'api*) echo org/b; echo org/a ;;', '');
  assert.deepEqual(listRepos('org'), ['org/a', 'org/b']);
  const call = fs.readFileSync(log, 'utf8');
  assert.match(call, /orgs\/org\/repos/);
  assert.match(call, /--paginate/);
  assert.match(call, /\.archived \| not/);
  assert.match(call, /\.has_issues/);
});

test('one run reads issues from every org repo and groups them in one request', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[]' ;;
  api*) printf 'org/a\\norg/b\\n' ;;
  *"-R org/a"*) echo '[{"number":1,"title":"hook bug","body":"","labels":[]}]' ;;
  *"-R org/b"*) echo '[{"number":1,"title":"same hook bug","body":"","labels":[]}]' ;;
  *create*) echo https://github.com/org/a/issues/5 ;;`, '## Hooks\n- org/a#1 hook bug: x\n- org/b#1 same hook bug: y');
  main(repoEnv());
  const calls = fs.readFileSync(log, 'utf8');
  assert.match(calls, /^issue list -R org\/a /m);
  assert.match(calls, /^issue list -R org\/b /m);
  const create = calls.slice(calls.indexOf('issue create'));
  assert.match(create, /org\/a#1 hook bug/);
  assert.match(create, /org\/b#1 same hook bug/);
  assert.match(create, /2 open issues in 2 repos/);
});

test('same issue number in two repos counts as two issues, each listed once', () => {
  const cross = [{ repo: 'org/a', number: 1, title: 'x', body: '', labels: [] }, { repo: 'org/b', number: 1, title: 'x', body: '', labels: [] }];
  const both = '## G\n- org/a#1 x: ok\n- org/b#1 x: ok';
  assert.equal(triage(cross, ['a'], () => both).summary, both);
  for (const out of ['- org/a#1 x: ok', '- org/a#1 x: ok\n- org/a#1 x: ok', '- org/a#1 x\n- org/b#1 x\n- org/c#1 x']) {
    assert.throws(() => triage(cross, ['a'], () => out), /No model gave a full summary/);
  }
});

test('the summary issue itself is left out, and a repo that fails to list is skipped and named', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[{"number":9,"title":"Daily issue triage summary"}]' ;;
  api*) printf 'org/a\\norg/b\\n' ;;
  *"-R org/a"*) echo '[{"number":9,"title":"Daily issue triage summary","body":"","labels":[]},{"number":2,"title":"t","body":"","labels":[]}]' ;;
  *"-R org/b"*) exit 1 ;;`, '- org/a#2 t: ok');
  main(repoEnv());
  const calls = fs.readFileSync(log, 'utf8');
  const edit = calls.slice(calls.indexOf('issue edit 9'));
  assert.match(edit, /1 open issues in 1 repos/);
  assert.match(edit, /Skipped repos: org\/b/);
});

test('input too large for the budget fails before any request', () => {
  const big = Array.from({ length: 2000 }, (_, i) => ({ number: i + 1, title: 't', body: 'x'.repeat(1200), labels: [] }));
  let calls = 0;
  assert.throws(() => triage(big, ['a'], () => { calls += 1; return ''; }), /above the budget/);
  assert.equal(calls, 0);
});

test('a dry run prints the summary to the log and job summary and writes nothing to GitHub', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[]' ;;
  api*) echo org/a ;;
  *--limit*) echo '[{"number":1,"title":"a","body":"","labels":[]}]' ;;`, '- org/a#1 a: ok');
  const summaryFile = path.join(path.dirname(log), 'step-summary.md');
  const out = [];
  t.mock.method(console, 'log', (m) => out.push(m));
  main({ ...repoEnv(), TRIAGE_DRY_RUN: 'true', GITHUB_STEP_SUMMARY: summaryFile });
  assert.doesNotMatch(fs.readFileSync(log, 'utf8'), /issue (create|edit|pin)/);
  assert.match(out.join('\n'), /- org\/a#1 a: ok/);
  assert.match(fs.readFileSync(summaryFile, 'utf8'), /- org\/a#1 a: ok/);
});
