import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { restoreWorktree } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { git, originRepo, own } from "../../merge-helpers.ts";

/** Holds `.git/config.lock` in `repo` and frees it after `ms`. */
function holdConfigLock(repo: string, ms: number) {
	const lock = path.join(repo, ".git", "config.lock");
	fs.writeFileSync(lock, "");
	setTimeout(() => fs.rmSync(lock, { force: true }), ms);
}

describe("a worktree start while .git/config is locked", () => {
	test("sets the branch upstream once the lock is released", async () => {
		const repo = originRepo("config-lock");
		holdConfigLock(repo, 250);
		const tree = await own(repo, "own-config-lock");
		assert.equal(git(repo, "config", `branch.${tree.branch}.remote`), "origin");
		assert.equal(git(repo, "config", `branch.${tree.branch}.merge`), `refs/heads/${tree.branch}`);
	});

	test("restores a gone worktree once the lock is released", async () => {
		const repo = originRepo("config-lock-restore");
		const tree = await own(repo, "own-config-lock-restore");
		git(repo, "worktree", "remove", "--force", tree.path);
		git(repo, "config", "--unset", `branch.${tree.branch}.remote`);
		holdConfigLock(repo, 250);
		await restoreWorktree({ ...tree, pushedRef: `origin/${tree.branch}` }, undefined);
		assert.ok(fs.existsSync(tree.path));
	});
});
