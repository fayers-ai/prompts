// Fast-forwards the primary checkout of a repo matched by `work.own_repos` (`ownRepos` in forks.json) before a fork worktree starts from it. No commands, config keys or env vars of its own.

import { isOwnRepo } from "../../core/repos/own-repos.js";
import type { Ran } from "../../core/landing.js";

type Git = (cwd: string, ...args: string[]) => Promise<Ran>;

/** The `host/path` of a git remote URL of any host, such as `git@host:team/tool.git` or `https://host/team/tool`. */
const remotePath = (url: string) => {
	const bare = url.trim().replace(/\/$/, "").replace(/\.git$/, "");
	return bare.includes("://") ? bare.split("://")[1].replace(/^[^@/]*@/, "") : bare.replace(/^[^@/]*@/, "").replace(":", "/");
};

const plural = (count: number) => `${count} commit${count === 1 ? "" : "s"}`;

/**
 * Fetches the remote of the repo at `repo` when it matches `patterns`, then fast-forwards it when it is clean, on its branch and has no unpushed commits.
 * Returns whether the repo is an own repo, and a note saying how far it is behind when it could not be fast-forwarded. Never rebases, resets or touches a dirty checkout.
 */
export async function refreshOwnCheckout(repo: string, patterns: readonly string[], git: Git): Promise<{ own: boolean; note?: string }> {
	const url = await git(repo, "config", "--get", "remote.origin.url");
	if (url.code || !isOwnRepo(remotePath(url.out), patterns)) return { own: false };
	await git(repo, "fetch", "-q", "--prune", "origin");
	const branch = (await git(repo, "rev-parse", "--abbrev-ref", "HEAD")).out.trim();
	const upstream = await git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}");
	const ref = upstream.code ? `origin/${branch}` : upstream.out.trim();
	if ((await git(repo, "rev-parse", "--verify", "-q", ref)).code) return { own: true };
	const counts = await git(repo, "rev-list", "--left-right", "--count", `HEAD...${ref}`);
	if (counts.code) return { own: true };
	const [ahead, behind] = counts.out.trim().split(/\s+/).map(Number);
	if (!behind) return { own: true };
	const clean = (await git(repo, "status", "--porcelain", "--untracked-files=no")).out.trim() === "";
	if (clean && !ahead && (await git(repo, "merge", "--ff-only", ref)).code === 0) return { own: true };
	return { own: true, note: `${repo} is ${plural(behind)} behind ${ref}${ahead ? ` and ${plural(ahead)} ahead` : ""}, so it was not fast-forwarded. Read its files from the fetched ${ref}.` };
}
