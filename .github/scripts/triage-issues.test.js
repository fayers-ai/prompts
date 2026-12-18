const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { askClaude, askModel, triageModels, askPi, piModelsConfig, buildBatches, plannedMerges, listRepos, main, triage, MAX_REQUESTS, MAX_BATCH_ISSUES } = require('./triage-issues.js');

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

const repoEnv = () => ({ ...process.env, GITHUB_REPOSITORY: 'org/a', TRIAGE_MODEL: 'm', TRIAGE_MERGE: 'false' });

test('a failed pin fails the run and keeps the summary issue for the next run to pin', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[{"number":9,"title":"Daily issue triage summary"}]' ;;
  api*) echo org/a ;;
  *--limit*) echo '[{"number":1,"title":"a","body":"","labels":[]}]' ;;
  *pin*) exit 1 ;;`, '- org/a#1 a: ok');
  assert.throws(() => main(repoEnv()), /issue pin 9/);
  const calls = fs.readFileSync(log, 'utf8');
  assert.match(calls, /^issue edit 9 /m);
  assert.match(calls, /^issue pin 9$/m);
  assert.doesNotMatch(calls, /^issue close/m);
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

test('the summary issue itself is left out, and a repo that fails to list aborts the run', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[{"number":9,"title":"Daily issue triage summary"}]' ;;
  api*) printf 'org/a\\norg/b\\n' ;;
  *"-R org/a"*) echo '[{"number":9,"title":"Daily issue triage summary","body":"","labels":[]},{"number":2,"title":"t","body":"","labels":[]}]' ;;
  *"-R org/b"*) exit 1 ;;`, '- org/a#2 t: ok');
  assert.throws(() => main(repoEnv()));
  assert.doesNotMatch(fs.readFileSync(log, 'utf8'), /issue (create|edit|pin)/);
});

test('no open issues rewrites the existing summary with an explicit empty result', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[{"number":9,"title":"Daily issue triage summary"}]' ;;
  api*) echo org/a ;;
  *--limit*) echo '[]' ;;`, '');
  main(repoEnv());
  const calls = fs.readFileSync(log, 'utf8');
  assert.match(calls, /^issue edit 9 --body No open issues/m);
});

test('a summary issue created in this run is closed when pinning fails', (t) => {
  const log = fakeTools(t, `  *--search*) echo '[]' ;;
  api*) echo org/a ;;
  *--limit*) echo '[{"number":1,"title":"a","body":"","labels":[]}]' ;;
  *create*) echo https://github.com/org/a/issues/7 ;;
  *pin*) exit 1 ;;`, '- org/a#1 a: ok');
  assert.throws(() => main(repoEnv()), /issue pin/);
  assert.match(fs.readFileSync(log, 'utf8'), /^issue close https:\/\/github.com\/org\/a\/issues\/7$/m);
});

test('issues with a linked PR or an In Progress status are marked in the prompt', () => {
  const pr = { repository: { name: 'a', owner: { login: 'org' } }, number: 4 };
  const marked = [
    { repo: 'org/a', number: 1, title: 'x', body: '', labels: [], closedByPullRequestsReferences: [pr] },
    { repo: 'org/a', number: 2, title: 'y', body: '', labels: [], projectItems: [{ status: { name: 'In Progress' } }] },
    { repo: 'org/a', number: 3, title: 'z', body: '', labels: [] },
  ];
  const text = buildBatches(marked)[0].map((i) => i.text).join('\n');
  assert.match(text, /org\/a#1 x \[in progress: PR org\/a#4\]/);
  assert.match(text, /org\/a#2 y \[in progress: In Progress\]/);
  assert.doesNotMatch(text, /org\/a#3 z \[in progress/);
});

test('only groups of two or more issues that nobody works on are merged', () => {
  const mk = (number, extra = {}) => ({ repo: 'org/a', number, title: `t${number}`, body: '', labels: [], ...extra });
  const issues = [mk(1), mk(2), mk(3), mk(4, { projectItems: [{ status: { name: 'In review' } }] }), mk(5), mk(6)];
  const summary = '## Hooks\n- org/a#1 a\n- org/a#2 b\n## Mixed\n- org/a#3 c\n- org/a#4 d\n## Single\n- org/a#5 e\n## In progress\n- org/a#6 f';
  const merges = plannedMerges(summary, issues);
  assert.deepEqual(merges.map((g) => [g.title, g.issues.map((i) => i.number)]), [['Hooks', [1, 2]]]);
});

test('a merge creates one combined issue and closes the originals; a dry run only plans it', (t) => {
  const cases = `  *--search*) echo '[]' ;;
  api*) echo org/a ;;
  *--limit*) echo '[{"number":1,"title":"a","body":"","labels":[]},{"number":2,"title":"b","body":"","labels":[]}]' ;;
  *create*) echo https://github.com/org/a/issues/8 ;;`;
  const out = '## Hooks\n- org/a#1 a: x\n- org/a#2 b: y';
  const dryLog = fakeTools(t, cases, out);
  t.mock.method(console, 'log', () => {});
  main({ ...repoEnv(), TRIAGE_MERGE: 'true', TRIAGE_DRY_RUN: 'true' });
  assert.doesNotMatch(fs.readFileSync(dryLog, 'utf8'), /issue (create|close)/);
  const log = fakeTools(t, cases, out);
  main({ ...repoEnv(), TRIAGE_MERGE: 'true' });
  const calls = fs.readFileSync(log, 'utf8');
  assert.match(calls, /^issue create -R org\/a --title Merged: Hooks --body \[LLM\]/m);
  assert.match(calls, /^issue close 1 -R org\/a .*Merged into https:\/\/github.com\/org\/a\/issues\/8$/m);
  assert.match(calls, /^issue close 2 -R org\/a /m);
  assert.match(calls, /## Merged/);
});

test('the workflow does not fall back to github.token and fails on an empty app token', () => {
  const yml = fs.readFileSync(path.join(__dirname, '..', 'workflows', 'issue-triage.yml'), 'utf8');
  assert.doesNotMatch(yml, /github\.token/);
  assert.match(yml, /-z "\$APP_TOKEN"/);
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

test('a batch never holds more issues than the model can list within its output limit', () => {
  const many = Array.from({ length: 120 }, (_, i) => ({ number: i + 1, title: 't', body: 'x', labels: [] }));
  for (const batch of buildBatches(many)) assert.ok(batch.length <= MAX_BATCH_ISSUES);
});

test('askPi raises the output cap, turns thinking off and retries a 429 once', () => {
  const runs = [];
  const sleeps = [];
  const exec = (_cmd, args, opts) => {
    const dir = opts.env.PI_CODING_AGENT_DIR;
    runs.push({ args, models: JSON.parse(fs.readFileSync(path.join(dir, 'models.json'), 'utf8')) });
    if (runs.length === 1) throw Object.assign(new Error('failed'), { stderr: '429 rate limited' });
    return 'ok';
  };
  assert.equal(askPi('openrouter/free', 'p', {}, { exec, sleep: (ms) => sleeps.push(ms) }), 'ok');
  assert.equal(runs.length, 2);
  assert.equal(sleeps.length, 1);
  assert.equal(runs[0].args[runs[0].args.indexOf('--thinking') + 1], 'off');
  assert.ok(runs[0].models.providers.openrouter.modelOverrides['openrouter/free'].maxTokens > 4096);
  const other = () => { throw new Error('boom'); };
  assert.throws(() => askPi('m', 'p', {}, { exec: other, sleep: () => sleeps.push(1) }), /boom/);
  assert.equal(sleeps.length, 1);
});

test('pi config tags OpenRouter requests with the run trace id and the model as span name', () => {
  const config = piModelsConfig('a/b:free', { GITHUB_RUN_ID: '123' });
  const [entry] = config.providers.openrouter.models;
  assert.equal(entry.id, 'a/b:free');
  assert.deepEqual(entry.samplingParams, { trace: { trace_id: '123', span_name: 'a/b:free' } });
  assert.deepEqual(piModelsConfig('m', {}).providers.openrouter.models[0].samplingParams, { trace: { span_name: 'm' } });
});

test('askClaude runs the Claude Code CLI with no tools, the system prompt and the prompt on stdin', () => {
  const calls = [];
  const exec = (cmd, args, opts) => { calls.push({ cmd, args, opts }); return 'out'; };
  assert.equal(askClaude('p', { CLAUDE_CODE_OAUTH_TOKEN: 't' }, { exec }), 'out');
  assert.equal(calls[0].cmd, 'claude');
  assert.ok(calls[0].args.includes('--print'));
  assert.equal(calls[0].args[calls[0].args.indexOf('--tools') + 1], '');
  assert.equal(calls[0].opts.input, 'p');
  assert.equal(calls[0].opts.env.CLAUDE_CODE_OAUTH_TOKEN, 't');
});

test('Claude comes first only when the token is set, and OpenRouter models stay as the fallback', () => {
  assert.deepEqual(triageModels({ TRIAGE_MODEL: 'a', TRIAGE_FALLBACK_MODEL: 'b' }), ['a', 'b']);
  assert.deepEqual(triageModels({ CLAUDE_CODE_OAUTH_TOKEN: 't', TRIAGE_MODEL: 'a', TRIAGE_FALLBACK_MODEL: 'b' }), ['claude', 'a', 'b']);
  assert.deepEqual(triageModels({ CLAUDE_CODE_OAUTH_TOKEN: 't' }), ['claude']);
});

test('a failed Claude run falls back to the OpenRouter model', () => {
  const asked = [];
  const ask = (model, prompt, env) => askModel(model, prompt, env, {
    claude: () => { throw new Error('usage limit'); },
    pi: (m, p) => { asked.push(m); return echo(m, p); },
  });
  const result = triage(issues, ['claude', 'a'], ask);
  assert.equal(result.model, 'a');
  assert.deepEqual(asked, ['a']);
});

test('the workflow passes the Claude token, installs Claude Code and runs without an OpenRouter key', () => {
  const yml = fs.readFileSync(path.join(__dirname, '..', 'workflows', 'issue-triage.yml'), 'utf8');
  assert.match(yml, /CLAUDE_CODE_OAUTH_TOKEN: \$\{\{ secrets\.CLAUDE_CODE_OAUTH_TOKEN \}\}/);
  assert.match(yml, /@anthropic-ai\/claude-code/);
  assert.match(yml, /HAS_KEY: \$\{\{ secrets\.OPENROUTER_API_KEY != '' \|\| secrets\.CLAUDE_CODE_OAUTH_TOKEN != '' \}\}/);
});
