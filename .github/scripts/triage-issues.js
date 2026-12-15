// Daily issue triage: reads every open issue in every non-archived repo of the org, asks a free OpenRouter model through pi in print mode
// to group them, and edits one summary issue. Run by .github/workflows/issue-triage.yml.
// The summary issue lives in the current repo. Related issues are grouped across repos.
// Env: GH_TOKEN (must reach every org repo), GITHUB_REPOSITORY, TRIAGE_ORG (default: owner of GITHUB_REPOSITORY), OPENROUTER_API_KEY, TRIAGE_MODEL, TRIAGE_FALLBACK_MODEL (OpenRouter model ids).
// TRIAGE_DRY_RUN=true prints the summary to the log and GITHUB_STEP_SUMMARY and writes nothing to GitHub.
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const SUMMARY_TITLE = 'Daily issue triage summary';
const BODY_LIMIT = 1200;
const BATCH_LIMIT = 40000;
// Free OpenRouter models allow 20 requests per minute and 50 per day. One run, fallback included, stays within both.
const MAX_REQUESTS = 20;
const ISSUE_LIMIT = 1000;

const SYSTEM_PROMPT =
  'You triage GitHub issues from several repos. Reply with Markdown only. ' +
  'Group related issues under short headings, and put issues about the same topic together even when they are in different repos. ' +
  'List each issue as "- <id> <title>: <one short sentence>", where <id> is the issue id exactly as given, such as owner/repo#12. ' +
  'Mention every issue exactly once.';

// An issue id is owner/repo#number. An issue without a repo has the id #number.
function refOf(issue) {
  return `${issue.repo || ''}#${issue.number}`;
}

function describe(issue) {
  const body = (issue.body || '').replace(/\s+/g, ' ').trim().slice(0, BODY_LIMIT);
  const labels = (issue.labels || []).map((l) => l.name).join(', ');
  return `${refOf(issue)} ${issue.title}${labels ? ` [${labels}]` : ''}\n${body}`;
}

function buildBatches(issues) {
  const batches = [];
  let current = [];
  let size = 0;
  for (const issue of issues) {
    const text = describe(issue);
    if (current.length && size + text.length > BATCH_LIMIT) {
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

function askPi(model, prompt, env = process.env) {
  // Retries are off so one failed request cannot spend the daily limit several times.
  const agentDir = fs.mkdtempSync(path.join(os.tmpdir(), 'pi-triage-'));
  fs.writeFileSync(path.join(agentDir, 'settings.json'), JSON.stringify({ retry: { enabled: false } }));
  try {
    return execFileSync(
      'pi',
      ['--print', '--no-session', '--no-tools', '--no-extensions', '--no-skills', '--no-prompt-templates',
        '--no-context-files', '--no-mcp', '--provider', 'openrouter', '--model', model, '--system-prompt', SYSTEM_PROMPT],
      { input: prompt, encoding: 'utf8', env: { ...env, PI_CODING_AGENT_DIR: agentDir }, maxBuffer: 16 * 1024 * 1024 },
    );
  } finally {
    fs.rmSync(agentDir, { recursive: true });
  }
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
  const listed = JSON.parse(gh(['issue', 'list', '-R', repo, '--state', 'open', '--limit', String(ISSUE_LIMIT), '--json', 'number,title,body,labels']));
  if (listed.length >= ISSUE_LIMIT) throw new Error(`${repo} has ${ISSUE_LIMIT} or more open issues. The triage cannot read them all.`);
  return listed.map((i) => ({ ...i, repo }));
}

function main(env = process.env) {
  const current = env.GITHUB_REPOSITORY;
  const org = env.TRIAGE_ORG || (current || '').split('/')[0];
  if (!org) throw new Error('Set TRIAGE_ORG or GITHUB_REPOSITORY.');
  const summaryNumber = findSummaryNumber();
  const issues = [];
  const skipped = [];
  const repos = listRepos(org);
  for (const repo of repos) {
    try {
      issues.push(...listIssues(repo).filter((i) => !(repo === current && i.number === summaryNumber)));
    } catch (error) {
      skipped.push(repo);
      console.log(`::warning::Skipped ${repo}: ${error.message}`);
    }
  }
  if (!issues.length) {
    console.log('No open issues to triage.');
    return;
  }
  const models = [env.TRIAGE_MODEL, env.TRIAGE_FALLBACK_MODEL].filter(Boolean);
  const { summary, model } = triage(issues, models, (m, prompt) => askPi(m, prompt, env));
  const skippedNote = skipped.length ? ` Skipped repos: ${skipped.join(', ')}.` : '';
  const body = `${summary}\n\n---\nSummary of ${issues.length} open issues in ${repos.length - skipped.length} repos of \`${org}\` from \`${model}\`.${skippedNote} The daily triage job rewrites this issue.\n`;
  if (env.TRIAGE_DRY_RUN === 'true') {
    console.log(`Dry run. Nothing is written to GitHub.\n\n${body}`);
    if (env.GITHUB_STEP_SUMMARY) fs.appendFileSync(env.GITHUB_STEP_SUMMARY, `${body}\n`);
    return;
  }
  let target = String(summaryNumber);
  if (summaryNumber) gh(['issue', 'edit', target, '--body', body]);
  else target = gh(['issue', 'create', '--title', SUMMARY_TITLE, '--body', body]).trim();
  gh(['issue', 'pin', target]);
}

module.exports = { buildBatches, listRepos, main, summarize, triage, MAX_REQUESTS };

if (require.main === module) {
  try {
    main();
  } catch (error) {
    console.log(`::error::${error.message}`);
    process.exitCode = 1;
  }
}
