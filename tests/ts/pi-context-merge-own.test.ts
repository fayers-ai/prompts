import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { createWorktree, land, restoreWorktree, resumeWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, done, git, newRepo, scratch } from "./merge-helpers.ts";

describe("a writer that starts its own branch from a base ref", () => {
	function originRepo(name: string) {
		const repo = newRepo();
		const remote = path.join(scratch, `${name}.git`);
		git(scratch, "init", "-q", "--bare", remote);
		git(repo, "remote", "add", "origin", remote);
		git(repo, "push", "-q", "origin", "main");
		git(repo, "fetch", "-q", "origin");
		commit(repo, "local.txt", "1", "local only");
		return repo;
	}
	const own = (repo: string, name: string) => createWorktree(repo, path.join(scratch, "worktrees"), name, { base: "origin/main", branch: "feature/own" });

	test("starts on the named branch from the base, not the current branch", async () => {
		const repo = originRepo("start");
		const tree = await own(repo, "own-start");
		assert.equal(tree.branch, "feature/own");
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "feature/own");
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/main"));
	});

	test("lands by the branch push without escalating", async () => {
		const repo = originRepo("pushed");
		const tree = await own(repo, "own-pushed");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q", "origin", "HEAD");
		const before = git(repo, "rev-parse", "HEAD");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed");
		assert.match(landing.note ?? "", /landed on origin\/feature\/own by push/);
		assert.equal(git(repo, "rev-parse", "HEAD"), before);
	});

	async function stacked(name: string) {
		const repo = originRepo(name);
		git(repo, "push", "-q", "origin", "main:stack");
		git(repo, "fetch", "-q", "origin");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), `own-${name}`, { base: "origin/stack", branch: "feature/own" });
		commit(tree.path, "a.txt", "1", "pr work");
		return { repo, tree };
	}

	test("lands by the branch push when a merge deleted the base branch on the remote", async () => {
		const { repo, tree } = await stacked("base-gone");
		git(tree.path, "push", "-q", "origin", "HEAD");
		git(repo, "push", "-q", "origin", "--delete", "stack");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed", landing.reason);
		assert.match(landing.note ?? "", /landed on origin\/feature\/own by push/);
	});

	test("lands by push to its base and removes the branch", async () => {
		const { repo, tree } = await stacked("base-pushed");
		git(tree.path, "push", "-q", "origin", "HEAD:stack");
		const sha = git(tree.path, "rev-parse", "HEAD");
		assert.deepEqual(await land({ tree, first: done }), { state: "landed", sha, note: "landed on origin/stack by push" });
		assert.equal(git(repo, "branch", "--list", tree.branch), "");
	});

	test("removes a branch whose commits are only on the remote when nothing is left to land", async () => {
		const { repo, tree } = await stacked("base-moved");
		git(tree.path, "push", "-q", "origin", "HEAD:stack");
		git(tree.path, "branch", "-q", "--unset-upstream");
		assert.deepEqual(await land({ tree: { ...tree, start: undefined }, first: done }), { state: "landed", note: undefined });
		assert.equal(git(repo, "branch", "--list", tree.branch), "");
	});

	test("keeps a worktree with untracked files when nothing is left to land", async () => {
		const repo = originRepo("untracked");
		const tree = await own(repo, "own-untracked");
		fs.writeFileSync(path.join(tree.path, "notes.txt"), "keep me");
		assert.deepEqual(await land({ tree, first: done }), { state: "landed", note: `kept: untracked files: worktree kept at ${tree.path} on branch ${tree.branch}` });
		assert.equal(fs.readFileSync(path.join(tree.path, "notes.txt"), "utf8"), "keep me");
		assert.notEqual(git(repo, "branch", "--list", tree.branch), "");
	});

	test("lands a pushed branch it switched to when its own branch holds a patch main already has", async () => {
		const repo = originRepo("squashed");
		const tree = await own(repo, "own-squashed");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "switch", "-q", "-c", "squashed", "origin/main");
		git(tree.path, "cherry-pick", "feature/own");
		git(tree.path, "commit", "-q", "--amend", "-m", "pr work (#1)");
		git(tree.path, "push", "-q", "origin", "HEAD:main");
		git(tree.path, "switch", "-q", "-c", "feature/other", "origin/main");
		commit(tree.path, "b.txt", "1", "other work");
		git(tree.path, "push", "-q", "origin", "HEAD");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed", landing.reason);
		assert.equal(landing.note, "landed on origin/feature/other by push");
		assert.equal(git(repo, "branch", "--list", "feature/own"), "");
	});

	test("escalates and keeps the work when the base branch was deleted on the remote and the branch was not pushed", async () => {
		const { repo, tree } = await stacked("base-gone-unpushed");
		git(repo, "push", "-q", "origin", "--delete", "stack");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "escalated");
		assert.match(landing.reason ?? "", /feature\/own was not pushed/);
		assert.equal(landing.removed, false);
		assert.ok(fs.existsSync(tree.path));
		assert.equal(git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/feature/own"), git(tree.path, "rev-parse", "HEAD"));
	});

	test("escalates and keeps the work when the branch was not pushed", async () => {
		const repo = originRepo("unpushed");
		const tree = await own(repo, "own-unpushed");
		commit(tree.path, "a.txt", "1", "pr work");
		const before = git(repo, "rev-parse", "HEAD");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "escalated");
		assert.match(landing.reason ?? "", /feature\/own was not pushed/);
		assert.equal(git(repo, "rev-parse", "HEAD"), before);
		assert.ok(fs.existsSync(tree.path));
	});

	test("pushes with a plain git push", async () => {
		const repo = originRepo("plain");
		const tree = await own(repo, "own-plain");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "-c", "push.default=simple", "push", "-q");
		assert.equal(git(repo, "rev-parse", "origin/feature/own"), git(tree.path, "rev-parse", "HEAD"));
	});

	test("fetches the base and refuses a branch that exists on origin", async () => {
		const repo = originRepo("fetch");
		const other = path.join(scratch, "fetch-other");
		git(scratch, "clone", "-q", "-b", "main", path.join(scratch, "fetch.git"), other);
		commit(other, "up.txt", "1", "upstream moved");
		git(other, "push", "-q", "origin", "HEAD:main");
		const tree = await own(repo, "own-fetch");
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(other, "rev-parse", "HEAD"));
		git(other, "push", "-q", "origin", "HEAD:feature/taken");
		await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), "own-taken", { base: "origin/main", branch: "feature/taken" }), /feature\/taken/);
	});

	test("continues a branch that exists on origin and lands by a force-push to it", async () => {
		const repo = originRepo("existing");
		git(repo, "push", "-q", "origin", "HEAD:feature/pr");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-existing", { branch: "feature/pr" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/pr"));
		git(tree.path, "reset", "-q", "--hard", "HEAD~1");
		commit(tree.path, "a.txt", "1", "rewritten");
		git(tree.path, "push", "-q", "--force-with-lease");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed", landing.reason);
		assert.equal(git(repo, "rev-parse", "origin/feature/pr"), landing.sha);
	});

	test("a restored worktree continues from the pushed branch", async () => {
		const repo = originRepo("restore");
		const tree = await own(repo, "own-restore");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q");
		assert.equal((await land({ tree, first: done })).state, "landed");
		await restoreWorktree(tree);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/own"));
	});

	test("a restored worktree continues from the branch pushed under another name", async () => {
		const repo = originRepo("restore-renamed");
		const tree = await own(repo, "own-restore-renamed");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q", "-u", "origin", "HEAD:refs/heads/someone/feature-own");
		assert.equal((await land({ tree, first: done })).state, "landed");
		await restoreWorktree(tree);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/someone/feature-own"));
		assert.equal(git(tree.path, "rev-parse", "--abbrev-ref", "@{upstream}"), "origin/someone/feature-own");
	});

	test("a restored worktree with no upstream starts from the base", async () => {
		const repo = originRepo("restore-ambiguous");
		const tree = await own(repo, "own-restore-ambiguous");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q", "origin", "HEAD:refs/heads/aaa/one", "HEAD:refs/heads/zzz/two");
		assert.equal((await land({ tree, first: done })).state, "landed");
		await restoreWorktree(tree);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/main"));
	});

	test("a restored worktree whose upstream branch is gone starts from the branch of its own name", async () => {
		const repo = originRepo("restore-upstream-gone");
		const tree = await own(repo, "own-restore-upstream-gone");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q", "-u", "origin", "HEAD:refs/heads/someone/feature-own");
		assert.equal((await land({ tree, first: done })).state, "landed");
		const other = path.join(scratch, "restore-upstream-gone-other");
		git(scratch, "clone", "-q", git(repo, "remote", "get-url", "origin"), other);
		git(other, "switch", "-q", "-c", "work", "origin/someone/feature-own");
		commit(other, "b.txt", "1", "more work");
		git(other, "push", "-q", "origin", "HEAD:refs/heads/feature/own");
		git(other, "push", "-q", "origin", "--delete", "someone/feature-own");
		await restoreWorktree(tree);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/own"));
	});

	test("a restored worktree follows the push destination, not another branch at the pushed commit", async () => {
		const repo = originRepo("restore-destination");
		const tree = await own(repo, "own-restore-destination");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q", "origin", "HEAD:refs/heads/aaa/other");
		git(tree.path, "push", "-q", "-u", "origin", "HEAD:refs/heads/zzz/dest");
		commit(tree.path, "b.txt", "1", "later work");
		git(tree.path, "push", "-q", "origin", "HEAD:refs/heads/zzz/dest");
		git(tree.path, "reset", "-q", "--hard", "HEAD~1");
		assert.equal((await land({ tree, first: done })).state, "landed");
		await restoreWorktree(tree);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/zzz/dest"));
	});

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

	test("names a missing local branch when base names the branch", async () => {
		const repo = originRepo("kept-missing");
		git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature/pr");
		await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), "own-kept-missing", { base: "feature/pr", branch: "feature/pr" }), /no local branch feature\/pr: leave out base to continue origin\/feature\/pr$/);
		assert.equal(git(repo, "branch", "--list", "feature/pr"), "");
		const bare = originRepo("kept-missing-bare");
		await assert.rejects(createWorktree(bare, path.join(scratch, "worktrees"), "own-kept-missing-bare", { base: "feature/pr", branch: "feature/pr" }), /no local branch feature\/pr$/);
	});

	test("rejects a base without a branch", async () => {
		await assert.rejects(createWorktree(originRepo("nobranch"), path.join(scratch, "worktrees"), "own-nobranch", { base: "origin/main" }), /branch/);
	});
});
