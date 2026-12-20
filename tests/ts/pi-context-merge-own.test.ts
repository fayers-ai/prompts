import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { createWorktree, land, restoreWorktree, resumeWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, done, git, originRepo, own, scratch, stacked } from "./merge-helpers.ts";

describe("a writer that starts its own branch from a base ref", () => {
	test("starts on the named branch from the base, not the current branch", async () => {
		const repo = originRepo("start");
		const tree = await own(repo, "own-start");
		assert.equal(tree.branch, "feature/own");
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "feature/own");
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/main"));
	});

	test("starts from origin/<base> when the base branch exists only on the remote", async () => {
		const repo = originRepo("origin-only-base");
		git(repo, "push", "-q", "origin", "main:stack");
		git(repo, "fetch", "-q", "origin");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-origin-only", { base: "stack", branch: "feature/own" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/stack"));
	});

	test("starts an unqualified base at the freshly fetched origin tip, not the cached one", async () => {
		const repo = originRepo("origin-fresh-base");
		git(repo, "push", "-q", "origin", "main:stack");
		git(repo, "fetch", "-q", "origin");
		const cached = git(repo, "rev-parse", "origin/stack");
		const other = path.join(scratch, "other-fresh-base");
		git(scratch, "clone", "-q", git(repo, "remote", "get-url", "origin"), other);
		git(other, "checkout", "-q", "stack");
		commit(other, "new.txt", "1", "advance stack");
		git(other, "push", "-q", "origin", "stack");
		const advanced = git(other, "rev-parse", "HEAD");
		assert.notEqual(advanced, cached);
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-fresh", { base: "stack", branch: "feature/own" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), advanced);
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

	test("lands a branch whose pushed head is its commits rebased onto a newer main", async () => {
		const repo = originRepo("rebased");
		const tree = await own(repo, "own-rebased");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "switch", "-q", "-c", "other", "origin/main");
		commit(tree.path, "b.txt", "1", "newer main");
		git(tree.path, "push", "-q", "origin", "HEAD:main");
		git(tree.path, "cherry-pick", "feature/own");
		git(tree.path, "push", "-q", "--force", "origin", "HEAD:feature/own");
		git(tree.path, "switch", "-q", "feature/own");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed", landing.reason);
		assert.ok(!fs.existsSync(tree.path));
	});

	test("lands a branch whose pull request merged and whose remote branch was deleted", async () => {
		const repo = originRepo("merged-gone");
		const tree = await own(repo, "own-merged-gone");
		commit(tree.path, "a.txt", "1", "pr work");
		git(tree.path, "push", "-q", "origin", "HEAD");
		git(tree.path, "switch", "-q", "-c", "squashed", "origin/main");
		git(tree.path, "cherry-pick", "feature/own");
		git(tree.path, "commit", "-q", "--amend", "-m", "pr work (#1)");
		git(tree.path, "push", "-q", "origin", "HEAD:main");
		git(tree.path, "push", "-q", "origin", "--delete", "feature/own");
		git(tree.path, "switch", "-q", "feature/own");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed", landing.reason);
		assert.ok(!fs.existsSync(tree.path));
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

	for (const [name, holderName, pause] of [
		["", "restore-held-holder", false],
		[" in a paused rebase", "restore-rebase-holder", true],
		[" in a path with a newline", "restore-newline\nholder", false],
	] as const) {
		test(`a restored worktree names the fix when another worktree holds its branch${name}`, async () => {
			const repo = originRepo(holderName);
			const tree = await own(repo, `own-${holderName}`);
			commit(tree.path, "a.txt", "1", "pr work");
			fs.rmSync(tree.path, { recursive: true });
			git(repo, "worktree", "prune");
			const holder = path.join(scratch, holderName);
			git(repo, "worktree", "add", "-q", holder, tree.branch);
			if (pause) assert.throws(() => git(holder, "rebase", "-q", "--exec", "false", "HEAD~1"));
			await assert.rejects(restoreWorktree(tree), { message: `the local branch ${tree.branch} is checked out in ${fs.realpathSync(holder)}: remove that worktree, or pick a new branch name` });
		});
	}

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
});

describe("a branch held by a kept fork worktree", () => {
	const second = (repo: string, name: string) => createWorktree(repo, path.join(scratch, "worktrees"), name, { branch: "feature/own" });
	const heldBy = async (name: string, push: boolean) => {
		const repo = originRepo(name);
		const kept = await own(repo, `kept-${name}`);
		commit(kept.path, "a.txt", "1", "pr work");
		if (push) git(kept.path, "push", "-q", "origin", "HEAD");
		return { repo, kept };
	};

	test("is removed when it is clean and its tip is on origin", async () => {
		const { repo, kept } = await heldBy("held-clean", true);
		const next = await second(repo, "next-held-clean");
		assert.ok(!fs.existsSync(kept.path));
		assert.equal(git(next.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "origin/feature/own"));
	});

	for (const [name, change] of [["has uncommitted changes", (dir: string) => fs.writeFileSync(path.join(dir, "dirty.txt"), "x")]] as const) {
		test(`stays and refuses when it ${name}`, async () => {
			const { repo, kept } = await heldBy(`held-${name.replaceAll(" ", "-")}`, true);
			change(kept.path);
			await assert.rejects(second(repo, "next-held"), { message: /is checked out in/ });
			assert.ok(fs.existsSync(kept.path));
		});
	}

	test("still refuses by name when its directory was deleted but not pruned", async () => {
		const { repo, kept } = await heldBy("held-deleted", true);
		fs.rmSync(kept.path, { recursive: true, force: true });
		await assert.rejects(second(repo, "next-held-deleted"), { message: /is checked out in/ });
	});

	test("is taken over with its unpushed commits when it is clean and no process works in it", async () => {
		const { repo, kept } = await heldBy("held-unpushed", false);
		const tip = git(kept.path, "rev-parse", "HEAD");
		const next = await createWorktree(repo, path.join(scratch, "worktrees"), "next-held-unpushed", { branch: "feature/own", base: "feature/own" });
		assert.ok(!fs.existsSync(kept.path));
		assert.equal(git(next.path, "rev-parse", "HEAD"), tip);
	});

	test("stays and refuses when a process works in it", async () => {
		const { repo, kept } = await heldBy("held-live", false);
		const live = spawn("sleep", ["30"], { cwd: kept.path });
		try {
			await assert.rejects(second(repo, "next-held-live"), { message: /is checked out in/ });
			assert.ok(fs.existsSync(kept.path));
		} finally {
			live.kill();
		}
	});

	test("is taken over when a resumed fork restores its removed worktree", async () => {
		const { kept } = await heldBy("held-restore", false);
		const tip = git(kept.path, "rev-parse", "HEAD");
		const tree = { ...kept, path: path.join(scratch, "worktrees", "restored-held-restore") };
		await restoreWorktree(tree, path.join(scratch, "worktrees"));
		assert.ok(!fs.existsSync(kept.path));
		assert.equal(git(tree.path, "rev-parse", "HEAD"), tip);
	});

	test("is taken over when a finished fork is resumed with a new task", async () => {
		const { kept } = await heldBy("held-resume", false);
		const tip = git(kept.path, "rev-parse", "HEAD");
		const tree = { ...kept, path: path.join(scratch, "worktrees", "resumed-held-resume") };
		const resumed = await resumeWorktree(tree, path.join(scratch, "worktrees"), "resumed");
		assert.ok(!fs.existsSync(kept.path));
		assert.equal(git(resumed.path, "rev-parse", "HEAD"), tip);
	});
});

describe("a branch held by the kept worktree of a fork", () => {
	test("names the fork and says to fork_resume it", async () => {
		const repo = originRepo("held-by-fork");
		const tree = await own(repo, "own-held-by-fork");
		commit(tree.path, "a.txt", "1", "pr work");
		fs.writeFileSync(path.join(tree.path, "dirty.txt"), "x");
		registryOf().start({ id: "owner1", name: "ownerfork", role: "writer", state: "done", task: "t", startedAt: Date.now(), endedAt: Date.now(), tree });
		await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), "own-held-by-fork-2", { base: "origin/main", branch: tree.branch }), /the worktree of fork ownerfork: call fork_resume ownerfork with a task/);
	});
});

describe("a writer whose base is a ref of another remote", () => {
	for (const [form, base] of [["short", "upstream/main"], ["full", "refs/remotes/upstream/main"]]) {
		test(`fetches that remote first, so it starts at the remote tip (${form} ref)`, async () => {
			const repo = originRepo(`stale-upstream-${form}`);
			const remote = path.join(scratch, `stale-upstream-${form}-remote.git`);
			git(scratch, "clone", "-q", "--bare", repo, remote);
			git(repo, "remote", "add", "upstream", remote);
			git(repo, "fetch", "-q", "upstream");
			const other = path.join(scratch, `stale-upstream-${form}-other`);
			git(scratch, "clone", "-q", remote, other);
			commit(other, "new.txt", "1", "newer upstream");
			git(other, "push", "-q", "origin", "main");
			const tree = await createWorktree(repo, path.join(scratch, "worktrees"), `own-stale-${form}`, { base, branch: `feature/own-${form}` });
			assert.equal(git(tree.path, "rev-parse", "HEAD"), git(other, "rev-parse", "HEAD"));
		});
	}

	test("refuses an origin base when the origin fetch fails", async () => {
		const repo = originRepo("stale-origin");
		git(repo, "remote", "set-url", "origin", path.join(scratch, "missing.git"));
		await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), "own-stale-origin", { base: "origin/main", branch: "feature/own-origin" }), /could not fetch origin/);
	});

	test("refuses an unqualified base found only as a cached origin ref when the origin fetch fails", async () => {
		const repo = originRepo("stale-cached-base");
		git(repo, "push", "-q", "origin", "main:stack");
		git(repo, "fetch", "-q", "origin");
		git(repo, "remote", "set-url", "origin", path.join(scratch, "missing-cached.git"));
		await assert.rejects(createWorktree(repo, path.join(scratch, "worktrees"), "own-stale-cached", { base: "stack", branch: "feature/own-cached" }), /could not fetch origin for the base stack/);
	});

	test("keeps a local branch named like a remote's ref when that remote's fetch fails", async () => {
		const repo = originRepo("local-upstream-name");
		git(repo, "remote", "add", "upstream", path.join(scratch, "missing-upstream.git"));
		git(repo, "branch", "upstream/release");
		const tree = await createWorktree(repo, path.join(scratch, "worktrees"), "own-local-upstream", { base: "upstream/release", branch: "feature/own-local-upstream" });
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "upstream/release"));
	});
});

describe("a writer started from a linked worktree", () => {
	test("never removes that worktree when it holds the branch", async () => {
		const repo = originRepo("linked-target");
		const root = path.join(scratch, "worktrees");
		const linked = await createWorktree(repo, root, "linked-a");
		await assert.rejects(createWorktree(linked.path, root, "linked-b", { branch: linked.branch }), /: pick a new branch name$/);
		assert.ok(fs.existsSync(linked.path));
	});
});
