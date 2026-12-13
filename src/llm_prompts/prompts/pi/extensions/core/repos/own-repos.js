// Match a repo against the `work.own_repos` patterns of forks.json (`ownRepos`) as the shell guard does. Keep it free of pi imports.

const LISTED = /^(?:https:\/\/)?github\.com\/([\w.-]+\/[\w.-]+)$/;
const globOf = (/** @type {string} */ pattern) => new RegExp(`^${pattern.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".")}$`, "i");

/**
 * Whether a pattern matches a repo, which is an `owner/repo` slug, a `host/path` or a project name, in the remote forms the shell guard tries.
 * @param {string} repo
 * @param {readonly string[]} patterns
 */
export function isOwnRepo(repo, patterns) {
	const forms = repo.split("/").length === 2 ? [repo, `github.com/${repo}`, `https://github.com/${repo}`, `git@github.com:${repo}`] : [repo, `https://${repo}`];
	return patterns.some((pattern) => forms.some((form) => globOf(pattern).test(form)));
}

/**
 * The `owner/repo` of each pattern that names one GitHub repo with no glob.
 * @param {readonly string[]} patterns
 */
export const listedRepos = (patterns) => patterns.flatMap((pattern) => LISTED.exec(pattern)?.[1] ?? []);
