const { spawnSync } = require('child_process');

const DEFAULT_MIN_AGE_DAYS = 4;
const DAY_MS = 86400000;
const VERSION = /\bv\d+\.\d+\.\d+\b/g;

function versionParts(tag) {
  return tag.slice(1).split('.').map(Number);
}

function isNewer(a, b) {
  const [x, y] = [versionParts(a), versionParts(b)];
  const diff = x.findIndex((part, i) => part !== y[i]);
  return diff !== -1 && x[diff] > y[diff];
}

function regressionVersions(issues) {
  return new Set(issues.flatMap((issue) => `${issue.title}\n${issue.body ?? ''}`.match(VERSION) ?? []));
}

// releases: [{ tag, date }] with ISO dates. current: the release tag lts points at, or null.
function pickCandidate({ releases, current, now, minAgeDays, blocked }) {
  const cutoff = now - minAgeDays * DAY_MS;
  return (
    releases
      .filter((release) => Date.parse(release.date) <= cutoff)
      .filter((release) => !blocked.has(release.tag))
      .filter((release) => current === null || isNewer(release.tag, current))
      .sort((a, b) => (isNewer(a.tag, b.tag) ? -1 : 1))[0]?.tag ?? null
  );
}

function git(...args) {
  const result = spawnSync('git', args, { encoding: 'utf8' });
  if (result.status !== 0) throw new Error(`git ${args.join(' ')} failed: ${result.stderr}`);
  return result.stdout.trim();
}

function gh(...args) {
  const result = spawnSync('gh', args, { encoding: 'utf8' });
  if (result.status !== 0) throw new Error(`gh ${args.join(' ')} failed: ${result.stderr}`);
  return result.stdout;
}

function run(env = process.env) {
  const minAgeDays = Number(env.LTS_MIN_AGE_DAYS || DEFAULT_MIN_AGE_DAYS);
  if (!Number.isFinite(minAgeDays) || minAgeDays < 0) throw new Error(`Bad LTS_MIN_AGE_DAYS: ${env.LTS_MIN_AGE_DAYS}`);
  const releases = git('tag', '--list', 'v*.*.*', '--format=%(refname:short) %(creatordate:iso-strict)')
    .split('\n')
    .filter(Boolean)
    .map((line) => {
      const [tag, date] = line.split(' ');
      return { tag, date };
    })
    .filter((release) => /^v\d+\.\d+\.\d+$/.test(release.tag));
  const tagged = git('tag', '--list', 'lts') !== '';
  const current = tagged
    ? git('tag', '--points-at', 'lts^{commit}', '--list', 'v*.*.*')
        .split('\n')
        .filter((tag) => /^v\d+\.\d+\.\d+$/.test(tag))
        .sort((a, b) => (isNewer(a, b) ? -1 : 1))[0] ?? null
    : null;
  const issues = JSON.parse(
    gh('issue', 'list', '--label', 'regression', '--state', 'open', '--limit', '200', '--json', 'title,body'),
  );
  const pick = pickCandidate({ releases, current, now: Date.now(), minAgeDays, blocked: regressionVersions(issues) });
  if (pick === null) {
    console.log(`No release passes the gates. The lts tag stays at ${current ?? 'nothing'}.`);
    return null;
  }
  console.log(`Moving lts from ${current ?? 'nothing'} to ${pick}.`);
  if (env.LTS_DRY_RUN === 'true') return pick;
  git('tag', '--force', 'lts', `${pick}^{commit}`);
  git('push', '--force', 'origin', 'refs/tags/lts');
  return pick;
}

if (require.main === module) run();

module.exports = { isNewer, regressionVersions, pickCandidate, run };
