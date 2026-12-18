import assert from "node:assert/strict";
import path from "node:path";
import { describe, test } from "vitest";
import { land, resumeWorktree } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, done, git, pushedRepo, scratch, writer } from "../merge-helpers.ts";

/** A fork that pushed its own branch and landed, so a resume continues from the pushed tip. */
async function landedPush(name: string) {
	const { repo, remote } = pushedRepo(`resume-${name}`);
	const tree = await writer(repo, name);
	commit(tree.path, "a.txt", "1", "pushed work");
	git(tree.path, "push", "-q", "origin", `HEAD:${tree.branch}`);
	const tip = git(tree.path, "rev-parse", "HEAD");
	assert.equal((await land({ tree, first: done })).state, "landed");
	return { repo, remote, tree, tip, resume: () => resumeWorktree(tree, path.join(scratch, "worktrees"), name) };
}

describe("fork resume errors", () => {
	test("a resume whose repository directory is gone names that directory", async () => {
		const { tree } = await landedPush("repo-gone");
		const gone = path.join(scratch, "no-such-repo");
		await assert.rejects(resumeWorktree({ ...tree, repo: gone }, path.join(scratch, "worktrees"), "repo-gone"), (error: Error) => error.message.includes(gone) && /no longer exists/.test(error.message) && !/ENOENT/.test(error.message));
	});

	test("a resume fetches the pushed tip directly when the plain fetch did not bring it", async () => {
		const { repo, remote, tip, resume } = await landedPush("tip-fetch");
		git(remote, "config", "uploadpack.allowAnySHA1InWant", "true");
		git(repo, "config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main");
		for (const ref of git(repo, "for-each-ref", "--format=%(refname)", "refs/remotes/origin/fork").split("\n").filter(Boolean)) git(repo, "update-ref", "-d", ref);
		git(repo, "reflog", "expire", "--expire=now", "--all");
		git(repo, "gc", "-q", "--prune=now");
		assert.notEqual(spawnCat(repo, tip), 0);
		assert.equal(git((await resume()).path, "rev-parse", "HEAD"), tip);
	});
});

function spawnCat(repo: string, tip: string): number {
	try {
		git(repo, "cat-file", "-e", `${tip}^{commit}`);
		return 0;
	} catch {
		return 1;
	}
}
