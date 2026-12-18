// Daily issue triage: reads every open issue in every non-archived repo of the org, asks a free OpenRouter model through pi in print mode
// to group them, merges each group of related issues into one new issue (closing the originals), and edits one summary issue. Run by .github/workflows/issue-triage.yml.
// The summary issue lives in the current repo. Related issues are grouped across repos.
// Env: GH_TOKEN (must reach every org repo), GITHUB_REPOSITORY, TRIAGE_ORG (default: owner of GITHUB_REPOSITORY), OPENROUTER_API_KEY, TRIAGE_MODEL, TRIAGE_FALLBACK_MODEL (OpenRouter model ids),
// CLAUDE_CODE_OAUTH_TOKEN (optional, from `claude setup-token`: when set, the Claude Code CLI is tried first and the OpenRouter models are the fallback).
// Issues with a linked PR or an In progress / In review project status are shown as being worked on and never merged.
// TRIAGE_MERGE=false skips the merging. TRIAGE_DRY_RUN=true prints the summary and the planned merges to the log and GITHUB_STEP_SUMMARY and writes nothing to GitHub.
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const SUMMARY_TITLE = 'Daily issue triage summary';
const BODY_LIMIT = 1200;
const BATCH_LIMIT = 40000;
// A batch lists at most this many issues to keep the summary short enough for the output limit.
const MAX_BATCH_ISSUES = 25;
// Free OpenRouter models allow 20 requests per minute and 50 per day. One run, fallback included, stays within both.
const MAX_REQUESTS = 20;
const ISSUE_LIMIT = 1000;

const SYSTEM_PROMPT =
  'You triage GitHub issues from several repos. Reply with Markdown only. ' +
  'Group related issues under short headings, and put issues about the same topic together even when they are in different repos. ' +
  'List each issue as "- <id> <title>: <one short sentence>", where <id> is the issue id exactly as given, such as owner/repo#12. ' +
  'An issue marked [in progress ...] is already being worked on: put all of those under one heading called "In progress". ' +
  'Mention every issue exactly once.';

// An issue id is owner/repo#number. An issue without a repo has the id #number.
function refOf(issue) {
  return `${issue.repo || ''}#${issue.number}`;
}

function linkedPrs(issue) {
  return (issue.closedByPullRequestsReferences || []).map((pr) => `${pr.repository.owner.login}/${pr.repository.name}#${pr.number}`);
}

// The project status names, plus the linked PRs, of an issue that is already being worked on. Empty when it is not.
function progressOf(issue) {
  const statuses = (issue.projectItems || []).map((p) => p.status && p.status.name).filter((n) => /^in (progress|review)$/i.test(n || ''));
  const prs = linkedPrs(issue);
  return statuses.length || prs.length ? [...new Set(statuses), ...prs.map((p) => `PR ${p}`)].join(', ') : '';
}

function describe(issue) {
  const body = (issue.body || '').replace(/\s+/g, ' ').trim().slice(0, BODY_LIMIT);
  const labels = (issue.labels || []).map((l) => l.name).join(', ');
  const progress = progressOf(issue);
  return `${refOf(issue)} ${issue.title}${labels ? ` [${labels}]` : ''}${progress ? ` [in progress: ${progress}]` : ''}\n${body}`;
}

function buildBatches(issues) {
  const batches = [];
  let current = [];
  let size = 0;
  for (const issue of issues) {
    const text = describe(issue);
    if (current.length && (size + text.length > BATCH_LIMIT || current.length >= MAX_BATCH_ISSUES)) {
      batches.push(current);
      current = [];
      size = 0;
    }
    current.push({ ref: refOf(issue), text });
    size += text.length;
  }
  if (current.length) batches.push(current);
  return batches;
}

function wrongNumbers(output, numbers) {
  // Each issue needs exactly one list line "- #<number> ...", and no list line may name another number.
  const listed = [...output.matchAll(/^\s*[-*] ((?:[\w.-]+\/[\w.-]+)?#\d+)/gm)].map((m) => m[1]);
  const extra = listed.filter((n) => !numbers.includes(n));
  return [...numbers.filter((n) => listed.filter((l) => l === n).length !== 1), ...extra];
}

// Returns the grouped summary, or throws when any request fails or the text drops an issue.
function requestsNeeded(issues) {
  const batches = buildBatches(issues).length;
  return batches > 1 ? batches + 1 : batches;
}

function summarize(issues, ask) {
  const batches = buildBatches(issues);
  const parts = batches.map((batch) => {
    const numbers = batch.map((i) => i.ref);
    const out = ask(`Group these issues.\n\n${batch.map((i) => i.text).join('\n\n')}`).trim();
    const wrong = wrongNumbers(out, numbers);
    if (!out || wrong.length) throw new Error(`Model output has wrong issue lines: ${wrong.join(', ') || 'all'}`);
    return out;
  });
  if (parts.length === 1) return parts[0];
  const all = issues.map(refOf);
  const out = ask(`Merge these partial triage summaries into one grouped summary. Keep every issue line.\n\n${parts.join('\n\n')}`).trim();
  const wrong = wrongNumbers(out, all);
  if (!out || wrong.length) throw new Error(`Merged output has wrong issue lines: ${wrong.join(', ') || 'all'}`);
  return out;
}

// Tries each model in turn with one shared request budget. Throws when none gives a full summary.
function triage(issues, models, askModel) {
  const needed = requestsNeeded(issues);
  if (needed > MAX_REQUESTS) throw new Error(`Triage needs ${needed} requests, above the budget of ${MAX_REQUESTS}`);
  let requests = 0;
  const errors = [];
  for (const model of models) {
    const ask = (prompt) => {
      if (requests >= MAX_REQUESTS) throw new Error(`Request budget of ${MAX_REQUESTS} used up`);
      requests += 1;
      return askModel(model, prompt);
    };
    try {
      return { summary: summarize(issues, ask), model };
    } catch (error) {
      errors.push(`${model}: ${error.message}`);
      console.log(`::warning::Model ${model} failed: ${error.message}`);
    }
  }
  throw new Error(`No model gave a full summary.\n${errors.join('\n')}`);
}

// OpenRouter Broadcast groups requests by the trace fields: one trace per run, one span per model.
function piModelsConfig(model, env, extra = {}) {
  const trace = { ...(env.GITHUB_RUN_ID && { trace_id: env.GITHUB_RUN_ID }), span_name: model };
  return { providers: { openrouter: { ...extra, models: [{ id: model, api: 'openai-completions', maxTokens: MAX_OUTPUT_TOKENS, samplingParams: { trace } }] } } };
}

const RETRY_DELAY_MS = 20000;
const MAX_OUTPUT_TOKENS = 16384;
const sleepSync = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

// Pi's own retries are off so one failed request cannot spend the daily limit several times. A 429 comes from a shared upstream pool, so askPi retries it once after a short delay.
function askPi(model, prompt, env = process.env, { exec = execFileSync, sleep = sleepSync } = {}) {
  const agentDir = fs.mkdtempSync(path.join(os.tmpdir(), 'pi-triage-'));
  fs.writeFileSync(path.join(agentDir, 'settings.json'), JSON.stringify({ retry: { enabled: false } }));
  // The built-in output limit of openrouter/free is 4096 tokens, too few for a summary.
  const override = { maxTokens: MAX_OUTPUT_TOKENS };
  fs.writeFileSync(path.join(agentDir, 'models.json'),
    JSON.stringify(piModelsConfig(model, env, { modelOverrides: { [model]: override, 'openrouter/free': override } })));
  const run = () => exec(
    'pi',
    ['--print', '--no-session', '--no-tools', '--no-extensions', '--no-skills', '--no-prompt-templates',
      '--no-context-files', '--no-mcp', '--provider', 'openrouter', '--model', model, '--thinking', 'off', '--system-prompt', SYSTEM_PROMPT],
    { input: prompt, encoding: 'utf8', env: { ...env, PI_CODING_AGENT_DIR: agentDir }, maxBuffer: 16 * 1024 * 1024 },
  );
  try {
    try {
      return run();
    } catch (error) {
      if (!/\b429\b/.test(`${error.message} ${error.stdout || ''} ${error.stderr || ''}`)) throw error;
      sleep(RETRY_DELAY_MS);
      return run();
    }
  } finally {
    fs.rmSync(agentDir, { recursive: true });
  }
}

const CLAUDE_MODEL = 'claude';

// Claude Code is the only app that may use a subscription token, so the request goes through its CLI, with no tools.
function askClaude(prompt, env = process.env, { exec = execFileSync } = {}) {
  return exec('claude', ['--print', '--tools', '', '--system-prompt', SYSTEM_PROMPT],
    { input: prompt, encoding: 'utf8', env, maxBuffer: 16 * 1024 * 1024 });
}

function askModel(model, prompt, env = process.env, { claude = askClaude, pi = askPi } = {}) {
  return model === CLAUDE_MODEL ? claude(prompt, env) : pi(model, prompt, env);
}

function triageModels(env) {
  return [env.CLAUDE_CODE_OAUTH_TOKEN && CLAUDE_MODEL, env.TRIAGE_MODEL, env.TRIAGE_FALLBACK_MODEL].filter(Boolean);
}

function gh(args) {
  return execFileSync('gh', args, { encoding: 'utf8' });
}

function findSummaryNumber() {
  const found = JSON.parse(gh(['issue', 'list', '--state', 'open', '--search', `"${SUMMARY_TITLE}" in:title`, '--json', 'number,title']));
  const match = found.find((i) => i.title === SUMMARY_TITLE);
  return match ? match.number : null;
}

// Full names of the org repos that are not archived and have issues turned on.
function listRepos(org) {
  const out = gh(['api', '--paginate', `orgs/${org}/repos?type=all&per_page=100`,
    '--jq', '.[] | select((.archived | not) and .has_issues) | .full_name']);
  return out.split('\n').map((l) => l.trim()).filter(Boolean).sort();
}

function listIssues(repo) {
  const listed = JSON.parse(gh(['issue', 'list', '-R', repo, '--state', 'open', '--limit', String(ISSUE_LIMIT), '--json', 'number,title,body,labels,assignees,closedByPullRequestsReferences,projectItems']));
  if (listed.length >= ISSUE_LIMIT) throw new Error(`${repo} has ${ISSUE_LIMIT} or more open issues. The triage cannot read them all.`);
  return listed.map((i) => ({ ...i, repo }));
}

// Groups from the summary: a heading, then the issue ids listed under it.
function parseGroups(summary) {
  const groups = [];
  for (const line of summary.split('\n')) {
    const heading = line.match(/^#{1,6}\s+(.*\S)/);
    if (heading) groups.push({ title: heading[1].replace(/[*_`]/g, '').trim(), refs: [] });
    const item = line.match(/^\s*[-*] ((?:[\w.-]+\/[\w.-]+)?#\d+)/);
    if (item && groups.length) groups[groups.length - 1].refs.push(item[1]);
  }
  return groups;
}

// The groups to merge: two or more issues, none of them being worked on.
function plannedMerges(summary, issues) {
  const byRef = new Map(issues.map((i) => [refOf(i), i]));
  return parseGroups(summary)
    .map((g) => ({ title: g.title, issues: g.refs.map((r) => byRef.get(r)).filter(Boolean) }))
    .filter((g) => !/in progress/i.test(g.title) && g.issues.length >= 2 && !g.issues.some(progressOf));
}

// Opens one combined issue in the current repo per group and closes the originals with a link to it.
function mergeGroups(merges, current) {
  return merges.map((g) => {
    const list = g.issues.map((i) => `- ${refOf(i)} ${i.title}`).join('\n');
    const url = gh(['issue', 'create', '-R', current, '--title', `Merged: ${g.title}`,
      '--body', `[LLM] Combines these related issues. The triage job closed them.\n\n${list}\n`]).trim();
    for (const i of g.issues) gh(['issue', 'close', String(i.number), '-R', i.repo, '--reason', 'not planned', '--comment', `Merged into ${url}`]);
    return { ...g, url };
  });
}

function mergeNote(merges, done) {
  if (!merges.length) return '';
  const lines = merges.map((g, k) => `- ${g.title}: ${g.issues.map(refOf).join(', ')}${done ? ` -> ${done[k].url}` : ''}`);
  return `\n\n## ${done ? 'Merged' : 'Planned merges'}\n${lines.join('\n')}`;
}

function main(env = process.env) {
  const current = env.GITHUB_REPOSITORY;
  const org = env.TRIAGE_ORG || (current || '').split('/')[0];
  if (!org) throw new Error('Set TRIAGE_ORG or GITHUB_REPOSITORY.');
  const dry = env.TRIAGE_DRY_RUN === 'true';
  const summaryNumber = findSummaryNumber();
  const issues = [];
  const repos = listRepos(org);
  // A repo that cannot be read aborts the run, so the summary never covers only part of the org.
  for (const repo of repos) issues.push(...listIssues(repo).filter((i) => !(repo === current && i.number === summaryNumber)));
  let body;
  let merges = [];
  let done = null;
  if (!issues.length) {
    console.log('No open issues to triage.');
    body = `No open issues in ${repos.length} repos of \`${org}\`. The daily triage job rewrites this issue.\n`;
  } else {
    const { summary, model } = triage(issues, triageModels(env), (m, prompt) => askModel(m, prompt, env));
    if (env.TRIAGE_MERGE !== 'false' && current) merges = plannedMerges(summary, issues);
    if (!dry) done = mergeGroups(merges, current);
    body = `${summary}${mergeNote(merges, done)}\n\n---\nSummary of ${issues.length} open issues in ${repos.length} repos of \`${org}\` from \`${model}\`. The daily triage job rewrites this issue.\n`;
  }
  if (dry) {
    console.log(`Dry run. Nothing is written to GitHub.\n\n${body}`);
    if (env.GITHUB_STEP_SUMMARY) fs.appendFileSync(env.GITHUB_STEP_SUMMARY, `${body}\n`);
    return;
  }
  if (!issues.length && !summaryNumber) return;
  let target = String(summaryNumber);
  if (summaryNumber) gh(['issue', 'edit', target, '--body', body]);
  else target = gh(['issue', 'create', '--title', SUMMARY_TITLE, '--body', body]).trim();
  try {
    gh(['issue', 'pin', target]);
  } catch (error) {
    // A summary created this run is closed, so the next run does not find a duplicate that was never pinned.
    if (!summaryNumber) gh(['issue', 'close', target]);
    throw error;
  }
}

module.exports = { askClaude, askModel, triageModels, askPi, piModelsConfig, buildBatches, plannedMerges, listRepos, main, summarize, triage, MAX_REQUESTS, MAX_BATCH_ISSUES };

if (require.main === module) {
  try {
    main();
  } catch (error) {
    console.log(`::error::${error.message}`);
    process.exitCode = 1;
  }
}
