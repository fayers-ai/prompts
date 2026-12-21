import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { createWorktree, dropIfClean, land, restoreWorktree, moveWorktree, resumeWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { forksAgentDir, useEnv } from "./helpers.ts";
import { commit, done, git, writer, newRepo, originRepo, own, scratch } from "./merge-helpers.ts";

describe("a writer that starts its own branch from a base ref", () => {
	test("a continued run resumes on the pushed branch and pushes again as a fast-forward", async () => {
		const repo = originRepo("resume");
		const root = path.join(scratch, "worktrees");
		const first = await own(repo, "own-resume");
		commit(first.path, "a.txt", "1", "first round");
		git(first.path, "push", "-q");
		assert.equal((await land({ tree: first, first: done })).state, "landed");
		assert.ok(!fs.existsSync(first.path));
		const tree = await resumeWorktree(first, root, "own-resume");
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/own"));
		commit(tree.path, "b.txt", "1", "fix round");
		git(tree.path, "push", "-q");
		assert.equal(git(repo, "rev-parse", "origin/feature/own"), git(tree.path, "rev-parse", "HEAD"));
		assert.equal((await land({ tree, first: done })).state, "landed");
	});

	test("a continued run keeps the unpushed commits of a kept worktree", async () => {
		const repo = originRepo("kept");
		const first = await own(repo, "own-kept");
		commit(first.path, "a.txt", "1", "unpushed");
		assert.equal((await land({ tree: first, first: done })).state, "escalated");
		const tree = await resumeWorktree(first, path.join(scratch, "worktrees"), "own-kept");
		assert.equal(tree.path, first.path);
		assert.equal(git(tree.path, "log", "-1", "--format=%s"), "unpushed");
	});

	test("a worktree restored after its remote branch was deleted starts from its saved start commit", async () => {
		const repo = originRepo("restore-deleted");
		git(repo, "push", "-q", "origin", "HEAD:feature/gone");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-restore-deleted", { branch: "feature/gone" });
		assert.equal(tree.base, "origin/feature/gone");
		assert.equal((await land({ tree, first: { type: "fork-blocked", reason: "needs input" } })).removed, true);
		git(repo, "push", "-q", "origin", "--delete", "feature/gone");
		await restoreWorktree(tree);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), tree.start);
	});

	test("a worktree restored on a new branch pushes with a plain git push", async () => {
		const repo = originRepo("restore-new");
		const tree = await own(repo, "own-restore-new");
		assert.equal((await land({ tree, first: { type: "fork-blocked", reason: "needs input" } })).removed, true);
		await restoreWorktree(tree);
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "-c", "push.default=simple", "push", "-q");
		assert.equal(git(repo, "rev-parse", "origin/feature/own"), git(tree.path, "rev-parse", "HEAD"));
	});

	test("takes a free directory when an old worktree of the same name is left", async () => {
		const repo = originRepo("dir-left");
		const first = await own(repo, "own-dir-left");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-dir-left", { base: "origin/main", branch: "feature/second" });
		assert.equal(tree.path, `${first.path}-2`);
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "feature/second");
	});

	test("deletes the new branch when the worktree cannot be added", async () => {
		const repo = originRepo("add-fails");
		const root = path.join(scratch, "root-is-a-file");
		fs.writeFileSync(root, "");
		await assert.rejects(createWorktree(repo, root, "own-add-fails", { base: "origin/main", branch: "feature/own" }));
		assert.equal(git(repo, "branch", "--list", "feature/own"), "");
	});

	test("reuses a kept local branch that the base contains", async () => {
		const repo = originRepo("kept-branch");
		git(repo, "branch", "feature/own", "origin/main");
		git(repo, "push", "-q", "origin", "main");
		const tree = await own(repo, "own-kept-branch");
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/main"));
	});

	test("keeps a stale local copy of a branch on origin under a backup name and starts from its origin tip", async () => {
		const repo = originRepo("kept-backup");
		git(repo, "push", "-q", "origin", "origin/main:refs/heads/feature/pr");
		git(repo, "branch", "feature/pr");
		git(repo, "branch", "feature/pr-backup");
		git(repo, "branch", "feature/pr-backup-2/notes");
		const tip = git(repo, "rev-parse", "feature/pr");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-kept-backup", { branch: "feature/pr" });
		assert.equal(tree.backup, "feature/pr-backup-3");
		assert.equal(git(repo, "rev-parse", "feature/pr-backup-3"), tip);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/pr"));
		assert.equal(git(tree.path, "rev-parse", "--abbrev-ref", "@{upstream}"), "origin/feature/pr");
	});

	test("starts from a base that names the local branch it backs up", async () => {
		const repo = originRepo("kept-backup-base");
		git(repo, "branch", "feature/pr");
		const start = git(repo, "rev-parse", "feature/pr~1");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-kept-backup-base", { base: "feature/pr~1", branch: "feature/pr" });
		assert.equal(tree.backup, "feature/pr-backup");
		assert.equal(git(tree.path, "rev-parse", "HEAD"), start);
	});

	test("leaves a branch made by someone else after the backup rename", async () => {
		const repo = originRepo("kept-backup-race");
		git(repo, "push", "-q", "origin", "origin/main:refs/heads/feature/pr");
		git(repo, "branch", "feature/pr");
		const hook = path.join(repo, git(repo, "rev-parse", "--git-path", "hooks"), "reference-transaction");
		fs.writeFileSync(hook, `#!/bin/sh\n[ "$1" = committed ] && grep -q '0\\{40\\} refs/heads/feature/pr$' && [ ! -e raced ] && touch raced && git branch feature/pr HEAD\nexit 0\n`, { mode: 0o755 });
		await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), "own-kept-backup-race", { branch: "feature/pr" }), /kept as feature\/pr-backup/);
		assert.equal(git(repo, "rev-parse", "feature/pr"), git(repo, "rev-parse", "HEAD"));
	});

	for (const [kind, start] of [["diverged", "HEAD"], ["contained", "origin/main"]])
		test(`names the worktree that has a ${kind} local branch checked out, and the fix, and leaves the branch alone`, async () => {
			const repo = originRepo(`kept-checked-out-${kind}`);
			const other = path.join(scratch, `kept-checked-out-${kind}-other`);
			git(repo, "worktree", "add", "-q", "-b", "feature/pr", other, start);
			const tip = git(repo, "rev-parse", "feature/pr");
			await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), `own-kept-checked-out-${kind}`, { base: "origin/main", branch: "feature/pr" }), new RegExp(`checked out in ${fs.realpathSync(other)}: remove that worktree, or pick a new branch name$`));
			assert.equal(git(other, "symbolic-ref", "--short", "HEAD"), "feature/pr");
			assert.equal(git(repo, "rev-parse", "feature/pr"), tip);
		});

	test("says a kept fork worktree with uncommitted changes holds the branch, and says to commit or discard", async () => {
		const repo = originRepo("kept-dirty-held");
		const root = path.join(scratch, "worktrees");
		const tree = await createWorktree(repo, root, "own-kept-dirty", { base: "origin/main", branch: "feature/pr" });
		fs.writeFileSync(path.join(tree.path, "wip.txt"), "wip");
		await assert.rejects(createWorktree(repo, root, "own-kept-dirty-again", { base: "origin/main", branch: "feature/pr" }), new RegExp(`checked out in ${fs.realpathSync(tree.path)}, a kept fork worktree with uncommitted changes: commit or discard the changes there, then remove that worktree, or pick a new branch name$`));
	});

	test("continues a kept local branch ahead of its origin branch when base names the branch", async () => {
		const repo = originRepo("kept-rebased");
		git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
		git(repo, "switch", "-q", "-c", "feature/pr");
		commit(repo, "kept.txt", "1", "kept only");
		git(repo, "switch", "-q", "main");
		const tip = git(repo, "rev-parse", "feature/pr");
		const root = path.join(scratch, "worktrees");
		const tree = await createWorktree(repo, root, "own-kept-rebased", { base: "feature/pr", branch: "feature/pr" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), tip);
		assert.equal((await land({ tree, first: done })).state, "escalated");
		assert.equal(git(repo, "rev-parse", "feature/pr"), tip);
		git(tree.path, "push", "-q", "--force-with-lease");
		assert.equal((await land({ tree, first: done })).state, "landed");
	});

	test("keeps a continued local branch with no origin branch", async () => {
		const stale = originRepo("kept-stale");
		git(stale, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
		git(stale, "fetch", "-q", "origin");
		git(path.join(scratch, "kept-stale.git"), "branch", "-D", "feature/pr");
		for (const repo of [newRepo(), stale]) {
			git(repo, "branch", "feature/pr");
			const tip = git(repo, "rev-parse", "feature/pr");
			const tree = await createWorktree(repo, path.join(scratch, "worktrees"), `own-kept-${path.basename(repo)}`, { base: "feature/pr", branch: "feature/pr" });
			assert.equal((await land({ tree, first: { type: "fork-failed", reason: "stopped" } })).state, "escalated");
			assert.equal(git(repo, "rev-parse", "feature/pr"), tip);
		}
	});

	test("keeps a continued local branch whose origin branch was deleted during the run", async () => {
		for (const first of [done, { type: "fork-failed", reason: "stopped" } as const]) {
			const name = `kept-deleted-${first.type}`;
			const repo = originRepo(name);
			git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
			git(repo, "branch", "feature/pr");
			const tip = git(repo, "rev-parse", "feature/pr");
			const tree = await createWorktree(repo, path.join(scratch, "worktrees"), `own-${name}`, { base: "feature/pr", branch: "feature/pr" });
			git(path.join(scratch, `${name}.git`), "branch", "-D", "feature/pr");
			assert.equal((await land({ tree, first })).state, "escalated");
			assert.equal(git(repo, "rev-parse", "feature/pr"), tip);
		}
	});

	test("keeps a pushed branch whose origin branch was deleted before landing", async () => {
		const repo = originRepo("pushed-deleted");
		git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-pushed-deleted", { branch: "feature/pr" });
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q");
		git(path.join(scratch, "pushed-deleted.git"), "branch", "-D", "feature/pr");
		assert.equal((await land({ tree, first: done })).state, "escalated");
		assert.equal(git(repo, "rev-parse", "feature/pr"), git(tree.path, "rev-parse", "HEAD"));
	});

	test("keeps a branch whose origin branch was force-pushed during the run", async () => {
		const repo = originRepo("force-pushed");
		git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-force-pushed", { branch: "feature/pr" });
		const remote = path.join(scratch, "force-pushed.git");
		git(remote, "update-ref", "refs/heads/feature/pr", git(remote, "rev-parse", "main"));
		assert.equal((await land({ tree, first: done })).state, "escalated");
		assert.equal(git(repo, "rev-parse", "feature/pr"), git(tree.path, "rev-parse", "HEAD"));
	});

	test("continues from the origin tip when base names a branch that exists only on origin", async () => {
		const repo = originRepo("kept-missing");
		git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-kept-missing", { base: "feature/pr", branch: "feature/pr" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/pr"));
		const bare = originRepo("kept-missing-bare");
		await assert.rejects(createWorktree(bare, path.join(scratch, "worktrees"), "own-kept-missing-bare", { base: "feature/pr", branch: "feature/pr" }), /no local branch feature\/pr$/);
	});

	test("rejects a base without a branch", async () => {
		await assert.rejects(createWorktree(originRepo("nobranch"), path.join(scratch, "worktrees"), "own-nobranch", { base: "origin/main" }), /branch/);
	});
});

describe("a writer that starts its own branch without a base", () => {
	test("starts from the pushed tip, not from local commits the remote lacks", async () => {
		const repo = originRepo("nobase");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-nobase", { branch: "feature/nobase" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/main"));
		assert.equal(fs.existsSync(path.join(tree.path, "local.txt")), false);
	});

	describe("with own_base set to local", () => {
		useEnv(() => ({ PI_CODING_AGENT_DIR: forksAgentDir({ ownBase: "local" }) }));

		test("starts from the local branch, with its unpushed commits", async () => {
			const repo = originRepo("nobase-local");
			const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-nobase-local", { branch: "feature/nobase-local" });
			assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "HEAD"));
			assert.equal(fs.existsSync(path.join(tree.path, "local.txt")), true);
		});
	});

	describe("in an own repo with the default own_base", () => {
		useEnv(() => ({ PI_CODING_AGENT_DIR: forksAgentDir({ ownRepos: ["*"] }) }));

		test("starts from the local branch, with its unpushed commits", async () => {
			const repo = originRepo("nobase-ownrepo");
			const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-nobase-ownrepo", { branch: "feature/nobase-ownrepo" });
			assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "HEAD"));
			assert.equal(fs.existsSync(path.join(tree.path, "local.txt")), true);
		});
	});

	test("a resumed writer moves to an existing PR branch and pushes it", async () => {
		const repo = originRepo("move");
		git(repo, "push", "-q", "origin", "HEAD:feature/pr");
		const first = await writer(repo, "move");
		const tree = await moveWorktree(first, path.join(scratch, "worktrees"), "move", "feature/pr");
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "feature/pr");
		commit(tree.path, "p.txt", "1", "pr work");
		git(tree.path, "push", "-q", "origin", "HEAD");
		assert.equal(git(repo, "rev-parse", "origin/feature/pr"), git(tree.path, "rev-parse", "HEAD"));
	});

	test("a writer whose worktree was already removed clean moves to another branch", async () => {
		const repo = originRepo("move-gone");
		git(repo, "push", "-q", "origin", "HEAD:feature/pr");
		const first = await writer(repo, "move-gone");
		assert.ok(await dropIfClean(first));
		assert.ok(!fs.existsSync(first.path));
		const tree = await moveWorktree(first, path.join(scratch, "worktrees"), "move-gone", "feature/pr");
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "feature/pr");
	});

	test("a writer with unlanded work cannot move to another branch", async () => {
		const repo = originRepo("move-dirty");
		git(repo, "push", "-q", "origin", "HEAD:feature/pr");
		const first = await writer(repo, "move-dirty");
		commit(first.path, "a.txt", "1", "unlanded");
		await assert.rejects(moveWorktree(first, path.join(scratch, "worktrees"), "move-dirty", "feature/pr"), /has not landed \(unpushed: [0-9a-f]+ unlanded\), so it cannot move to feature\/pr/);
		assert.ok(fs.existsSync(first.path));
	});

	test("a writer whose commit already landed on the upstream moves to another branch", async () => {
		const repo = originRepo("move-landed");
		git(repo, "push", "-q", "origin", "HEAD:feature/pr");
		const first = await writer(repo, "move-landed");
		commit(first.path, "a.txt", "1", "landed work");
		commit(repo, "a.txt", "2", "landed work (#7)");
		git(repo, "push", "-q", "origin", "HEAD:main");
		const tree = await moveWorktree(first, path.join(scratch, "worktrees"), "move-landed", "feature/pr");
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "feature/pr");
	});
});
