import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { land, resumeWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, done, git, newRepo, scratch, writer } from "./merge-helpers.ts";

describe("landing", () => {
	describe("a fork whose commits were pushed to another remote branch", () => {
		let remoteCount = 0;
		async function pushedFork(name: string, moveMain = true, branch = "main") {
			const repo = newRepo();
			const remote = path.join(scratch, `remote${remoteCount++}.git`);
			git(scratch, "init", "-q", "--bare", remote);
			git(repo, "remote", "add", "origin", remote);
			if (branch !== "main") git(repo, "branch", "-m", "main", branch);
			git(repo, "push", "-q", "origin", branch);
			git(repo, "remote", "set-head", "origin", branch);
			const tree = await writer(repo, name);
			commit(tree.path, "a.txt", "1", "pushed work");
			git(tree.path, "push", "-q", "origin", "HEAD:pr-branch");
			if (moveMain) commit(repo, "b.txt", "main moved");
			return { repo, remote, tree };
		}

		test("lands there, not on its base", async () => {
			const { repo, tree } = await pushedFork("pushed");
			const before = git(repo, "rev-parse", "HEAD");
			const landing = await land({ tree, first: done });
			assert.equal(landing.state, "landed");
			assert.match(landing.note ?? "", /landed on origin\/pr-branch by push/);
			assert.equal(git(repo, "rev-parse", "HEAD"), before);
			assert.ok(!fs.existsSync(tree.path));
			assert.equal(git(repo, "branch", "--list", tree.branch), "");
		});

		for (const date of ["2000-01-01T00:00:00", "2090-01-01T00:00:00"]) {
			test(`lands there, leaving its base alone for the next writer, when the fork re-committed the pushed patches dated ${date}`, async () => {
				const name = `recommitted-${date.slice(0, 4)}`;
				const { repo, tree } = await pushedFork(name, false);
				git(tree.path, "commit", "-q", "--amend", "--no-edit", "--date", date);
				const before = git(repo, "rev-parse", "HEAD");
				const landing = await land({ tree, first: done });
				assert.equal(landing.state, "landed");
				assert.match(landing.note ?? "", /landed on origin\/pr-branch by push/);
				assert.equal(git(repo, "rev-parse", "HEAD"), before);
				assert.equal(git(repo, "branch", "--list", tree.branch), "");
				const next = await writer(repo, `${name}-next`);
				assert.ok(!fs.existsSync(path.join(next.path, "a.txt")));
			});
		}

		test("lands on its base, not by push, when a re-committed patch differs in whitespace or adds a merge", async () => {
			const spaced = await pushedFork("respaced", false);
			commit(spaced.tree.path, "a.txt", "1 ", "pushed work");
			git(spaced.tree.path, "reset", "-q", "--soft", "HEAD~2");
			git(spaced.tree.path, "commit", "-q", "-m", "pushed work");
			const merged = await pushedFork("merged", false);
			git(merged.tree.path, "commit", "-q", "--amend", "--no-edit", "--date", "2000-01-01T00:00:00");
			fs.writeFileSync(path.join(merged.tree.path, "c.txt"), "resolution");
			git(merged.tree.path, "add", "c.txt");
			const merge = git(merged.tree.path, "commit-tree", git(merged.tree.path, "write-tree"), "-p", "HEAD", "-p", "HEAD~1", "-m", "merge");
			git(merged.tree.path, "update-ref", "HEAD", merge);
			for (const { repo, tree } of [spaced, merged]) {
				const landing = await land({ tree, first: done });
				assert.equal(landing.state, "landed", tree.branch);
				assert.doesNotMatch(landing.note ?? "", /by push/, tree.branch);
				assert.equal(git(repo, "log", "-1", "--format=%s"), tree.branch === spaced.tree.branch ? "pushed work" : "merge", tree.branch);
			}
		});

		test("lands there when the fork amended its last commit after a push that shares its first commit", async () => {
			const { repo, tree } = await pushedFork("amended-last", false);
			commit(tree.path, "c.txt", "2", "second");
			git(tree.path, "push", "-q", "-f", "origin", "HEAD:pr-branch");
			git(tree.path, "commit", "-q", "--amend", "--no-edit", "--date", "2090-01-01T00:00:00");
			const before = git(repo, "rev-parse", "HEAD");
			const landing = await land({ tree, first: done });
			assert.match(landing.note ?? "", /landed on origin\/pr-branch by push/);
			assert.equal(git(repo, "rev-parse", "HEAD"), before);
		});

		test("lands on its upstream when a newer remote branch has the same tree", async () => {
			const { repo, tree } = await pushedFork("competing", false);
			git(tree.path, "branch", "-q", "--set-upstream-to=origin/pr-branch");
			git(tree.path, "commit", "-q", "--amend", "--no-edit", "--date", "2090-01-01T00:00:00");
			git(tree.path, "push", "-q", "origin", "HEAD:aa-newer");
			git(tree.path, "commit", "-q", "--amend", "--no-edit", "--date", "2091-01-01T00:00:00");
			const before = git(repo, "rev-parse", "HEAD");
			const landing = await land({ tree, first: done });
			assert.match(landing.note ?? "", /landed on origin\/pr-branch by push/);
			assert.equal(git(repo, "rev-parse", "HEAD"), before);
		});

		test("lands on its base when the remote tip reverted the pushed work the fork reapplied", async () => {
			const { repo, tree } = await pushedFork("reverted", false);
			git(tree.path, "revert", "--no-edit", "HEAD");
			git(tree.path, "push", "-q", "origin", "HEAD:pr-branch");
			git(tree.path, "reset", "-q", "--hard", "HEAD~1");
			git(tree.path, "commit", "-q", "--amend", "--no-edit", "--date", "2090-01-01T00:00:00");
			const landing = await land({ tree, first: done });
			assert.doesNotMatch(landing.note ?? "", /by push/);
			assert.equal(git(repo, "log", "-1", "--format=%s"), "pushed work");
		});

		test("lands on its base when its tree is the base tree and an unrelated remote branch has that tree", async () => {
			const repo = newRepo();
			const remote = path.join(scratch, `remote${remoteCount++}.git`);
			git(scratch, "init", "-q", "--bare", remote);
			git(repo, "remote", "add", "origin", remote);
			git(repo, "push", "-q", "origin", "main", "main:unrelated");
			const tree = await writer(repo, "empty");
			git(tree.path, "commit", "-q", "--allow-empty", "-m", "empty");
			const landing = await land({ tree, first: done });
			assert.doesNotMatch(landing.note ?? "", /by push/);
			assert.equal(git(repo, "log", "-1", "--format=%s"), "empty");
		});

		test("escalates when the remote branch is gone or the fetch fails, and keeps the work", async () => {
			const gone = await pushedFork("gone");
			git(gone.remote, "branch", "-q", "-D", "pr-branch");
			const unreachable = await pushedFork("unreachable");
			git(unreachable.repo, "remote", "set-url", "origin", path.join(scratch, "missing.git"));
			for (const { repo, tree } of [gone, unreachable]) {
				const landing = await land({ tree, first: done });
				assert.equal(landing.state, "escalated", tree.branch);
				assert.match(landing.reason ?? "", /do not sit on the current main/, tree.branch);
				assert.ok(fs.existsSync(tree.path), tree.branch);
				assert.notEqual(git(repo, "branch", "--list", tree.branch), "", tree.branch);
			}
		});

		test("escalates when only a remote that was not fetched holds a stale ref", async () => {
			const { repo, remote, tree } = await pushedFork("stale-remote");
			const stale = path.join(scratch, "stale.git");
			git(scratch, "init", "-q", "--bare", stale);
			git(repo, "remote", "add", "stale", stale);
			git(tree.path, "push", "-q", "stale", "HEAD:pr-branch");
			git(remote, "branch", "-q", "-D", "pr-branch");
			const landing = await land({ tree, first: done });
			assert.equal(landing.state, "escalated");
			assert.ok(fs.existsSync(tree.path));
			assert.notEqual(git(repo, "branch", "--list", tree.branch), "");
		});

		describe("escalating after the push", () => {
			const escalated = async (name: string, setup: (tree: Awaited<ReturnType<typeof writer>>, repo: string) => void, branch = "main") => {
				const { repo, tree } = await pushedFork(name, true, branch);
				setup(tree, repo);
				return { repo, tree, landing: await land({ tree, first: done }) };
			};
			const notes = (tree: { path: string }) => (fs.mkdirSync(path.join(tree.path, ".context")), fs.writeFileSync(path.join(tree.path, ".context", "notes.md"), "x"));

			test("removes the worktree and branch when only untracked .context files remain", async () => {
				const { repo, tree, landing } = await escalated("context-only", notes);
				assert.equal(landing.state, "escalated");
				assert.equal(landing.removed, true);
				assert.ok(!fs.existsSync(tree.path));
				assert.equal(git(repo, "branch", "--list", tree.branch), "");
			});

			test("removes them when origin/main holds the same patches", async () => {
				const { repo, tree, landing } = await escalated("on-main", (tree, repo) => {
					git(tree.path, "push", "-q", "origin", "--delete", "pr-branch");
					git(repo, "cherry-pick", tree.branch);
					git(repo, "push", "-q", "origin", "main");
					notes(tree);
				});
				assert.equal(landing.removed, true);
				assert.ok(!fs.existsSync(tree.path));
				assert.equal(git(repo, "branch", "--list", tree.branch), "");
			});

			test("removes them when the default branch that origin/HEAD names holds the same patches", async () => {
				const { repo, tree, landing } = await escalated("on-trunk", (tree, repo) => {
					git(tree.path, "push", "-q", "origin", "--delete", "pr-branch");
					git(repo, "cherry-pick", tree.branch);
					git(repo, "push", "-q", "origin", "trunk");
					notes(tree);
				}, "trunk");
				assert.equal(landing.removed, true);
				assert.ok(!fs.existsSync(tree.path));
				assert.equal(git(repo, "branch", "--list", tree.branch), "");
			});

			test("keeps them when a tracked file changed, another file is untracked, or a commit is not pushed", async () => {
				const cases: [string, (tree: Awaited<ReturnType<typeof writer>>) => void][] = [
					["tracked", (tree) => (notes(tree), fs.writeFileSync(path.join(tree.path, "a.txt"), "changed"))],
					["untracked", (tree) => (notes(tree), fs.writeFileSync(path.join(tree.path, "loose.txt"), "x"))],
					["unpushed", (tree) => (notes(tree), commit(tree.path, "c.txt", "1", "unpushed work"))],
				];
				for (const [name, setup] of cases) {
					const { repo, tree, landing } = await escalated(`keep-${name}`, setup);
					assert.equal(landing.state, "escalated", name);
					assert.equal(landing.removed, false, name);
					assert.ok(fs.existsSync(tree.path), name);
					assert.notEqual(git(repo, "branch", "--list", tree.branch), "", name);
				}
			});
		});

		test("escalates, keeping the worktree and its fork branch, when it pushed a branch it switched to but left fork commits unpushed", async () => {
			const { tree } = await pushedFork("switched");
			git(tree.path, "switch", "-q", "-c", "other", "main");
			commit(tree.path, "c.txt", "1", "other work");
			git(tree.path, "push", "-q", "origin", "HEAD:other-pr");
			git(tree.path, "push", "-q", "origin", "--delete", "pr-branch");
			const landing = await land({ tree, first: done });
			assert.equal(landing.state, "escalated");
			assert.match(landing.reason ?? "", /pushed origin\/other-pr but kept fork\/switched with unpushed commits/);
			assert.ok(fs.existsSync(tree.path));
		});

		test("lands by push when it pushed a branch it switched to, and a resume starts from the current branch", async () => {
			const { repo, tree } = await pushedFork("switched-clean");
			git(tree.path, "switch", "-q", "-c", "other-clean", "main");
			commit(tree.path, "c.txt", "1", "other work");
			git(tree.path, "push", "-q", "origin", "HEAD:other-clean-pr");
			const landing = await land({ tree, first: done });
			assert.equal(landing.state, "landed");
			assert.match(landing.note ?? "", /^landed on origin\/other-clean-pr by push$/);
			assert.equal(landing.sha, git(repo, "rev-parse", "other-clean"));
			assert.ok(!fs.existsSync(tree.path));
			assert.equal(git(repo, "branch", "--list", tree.branch), "");
			const resumed = await resumeWorktree(tree, path.join(scratch, "worktrees"), "switched-clean");
			assert.equal(git(resumed.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "main"));
		});

		for (const first of [done, { type: "fork-failed" as const, reason: "out of turns" }]) {
			test(`a resume continues from the pushed branch after a ${first.type} landing`, async () => {
				const { tree } = await pushedFork(`pr-resume-${first.type}`);
				const tip = git(tree.path, "rev-parse", "HEAD");
				await land({ tree, first });
				assert.ok(!fs.existsSync(tree.path));
				const resumed = await resumeWorktree(tree, path.join(scratch, "worktrees"), `pr-resume-${first.type}`);
				assert.equal(git(resumed.path, "rev-parse", "HEAD"), tip);
			});
		}

		async function landedOwnPush(name: string) {
			const fork = await pushedFork(name);
			git(fork.tree.path, "push", "-q", "origin", `HEAD:${fork.tree.branch}`);
			const tip = git(fork.tree.path, "rev-parse", "HEAD");
			assert.equal((await land({ tree: fork.tree, first: done })).state, "landed");
			assert.ok(!fs.existsSync(fork.tree.path));
			return { ...fork, tip, resume: () => resumeWorktree(fork.tree, path.join(scratch, "worktrees"), name) };
		}

		test("lands by a push of its own fork branch, and a resume continues from that pushed branch", async () => {
			const { tip, resume } = await landedOwnPush("own-push");
			assert.equal(git((await resume()).path, "rev-parse", "HEAD"), tip);
		});

		test("a second resume keeps the unpushed work of the first", async () => {
			const { resume } = await landedOwnPush("own-twice");
			const first = await resume();
			commit(first.path, "n.txt", "1", "unpushed work");
			const again = await resumeWorktree(first, path.join(scratch, "worktrees"), "own-twice");
			assert.equal(git(again.path, "rev-parse", "HEAD"), git(first.path, "rev-parse", "HEAD"));
		});

		test("a resume after a resumed run failed and its clean worktree was removed continues from the pushed branch", async () => {
			const { tip, resume } = await landedOwnPush("own-failed");
			const first = await resume();
			const landing = await land({ tree: first, first: { type: "fork-failed", reason: "turn budget" } });
			assert.equal(landing.state, "escalated");
			assert.equal(landing.removed, true);
			const again = await resumeWorktree(first, path.join(scratch, "worktrees"), "own-failed");
			assert.equal(git(again.path, "rev-parse", "HEAD"), tip);
		});

		test("a resume continues from the recorded pushed tip when the fetch fails", async () => {
			const { repo, tip, resume } = await landedOwnPush("own-offline");
			git(repo, "remote", "set-url", "origin", path.join(scratch, "missing.git"));
			assert.equal(git((await resume()).path, "rev-parse", "HEAD"), tip);
		});

		test("a resume ignores a same-name push remote branch from an earlier run", async () => {
			const { repo, tree, tip, resume } = await landedOwnPush("own-reused");
			git(repo, "push", "-q", "-f", "origin", `main:${tree.branch}`);
			assert.equal(git((await resume()).path, "rev-parse", "HEAD"), tip);
		});

		test("a resume starts afresh when the pushed work was squash merged", async () => {
			const { repo, remote, tip, resume } = await landedOwnPush("own-squashed");
			const clone = path.join(scratch, "squash-clone");
			git(scratch, "clone", "-q", "-b", "main", remote, clone);
			git(clone, "merge", "-q", "--squash", tip);
			git(clone, "commit", "-q", "-m", `${git(repo, "log", "-1", "--format=%s", tip)} (#1)`);
			git(clone, "push", "-q", "origin", "main");
			assert.equal(git((await resume()).path, "rev-parse", "HEAD"), git(repo, "rev-parse", "main"));
		});

		test("a resume starts afresh when the pushed work was fast-forward merged", async () => {
			const { repo, tip, resume } = await landedOwnPush("own-ff");
			git(repo, "push", "-q", "origin", `${tip}:refs/heads/main`);
			assert.equal(git((await resume()).path, "rev-parse", "HEAD"), git(repo, "rev-parse", "main"));
		});

		test("records the pushed remote tip when it moved past the fork's work", async () => {
			const { remote, tree } = await pushedFork("own-ahead");
			git(tree.path, "push", "-q", "origin", `HEAD:${tree.branch}`);
			const clone = path.join(scratch, "ahead-clone");
			git(scratch, "clone", "-q", "-b", tree.branch, remote, clone);
			commit(clone, "r.txt", "1", "remote work");
			git(clone, "push", "-q", "origin", tree.branch);
			assert.equal((await land({ tree, first: done })).state, "landed");
			assert.equal(tree.pushedTip, git(clone, "rev-parse", "HEAD"));
		});

		test("a resume after its work merged leaves a new writer on the same name alone", async () => {
			const { repo, tree, tip, resume } = await landedOwnPush("own-merged");
			git(repo, "merge", "-q", "--no-edit", tip);
			git(repo, "push", "-q", "origin", "main");
			const next = await writer(repo, "own-merged");
			assert.equal(next.path, tree.path);
			assert.notEqual((await resume()).path, next.path);
		});

		test("a resume fails when the recorded pushed tip is gone", async () => {
			const { tree, resume } = await landedOwnPush("own-gone");
			tree.pushedTip = "0".repeat(40);
			await assert.rejects(resume(), /pushed work of fork\/own-gone at 0+ is gone/);
		});

		test("escalates when it switched to an already pushed branch and pushed nothing new", async () => {
			const { repo, tree } = await pushedFork("switched-idle");
			git(repo, "switch", "-q", "-c", "existing");
			commit(repo, "e.txt", "1", "existing work");
			git(repo, "push", "-q", "origin", "existing");
			git(repo, "switch", "-q", "main");
			git(tree.path, "fetch", "-q", "origin");
			git(tree.path, "switch", "-q", "-c", "existing-copy", "origin/existing");
			const landing = await land({ tree, first: done });
			assert.equal(landing.state, "escalated");
			assert.match(landing.reason ?? "", /left fork\/switched-idle/);
		});
	});
});
