import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { createWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { git, newRepo, scratch } from "./merge-helpers.ts";

test("a writer worktree with no target starts from the commit of a detached HEAD", async () => {
	const repo = newRepo();
	const sha = git(repo, "rev-parse", "HEAD");
	git(repo, "checkout", "-q", "--detach");
	const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "detached-head", {});
	assert.equal(git(tree.path, "rev-parse", "HEAD"), sha);
});
