import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { land, resumeWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, done, git, newRepo, scratch, writer } from "./merge-helpers.ts";

describe("landing", () => {
	describe("a fork whose commits were pushed to another remote branch", () => {
		let remoteCount = 0;
		async function pushedFork(name: string) {
			const repo = newRepo();
			const remote = path.join(scratch, `remote${remoteCount++}.git`);
			git(scratch, "init", "-q", "--bare", remote);
			git(repo, "remote", "add", "origin", remote);
			git(repo, "push", "-q", "origin", "main");
			const tree = await writer(repo, name);
			commit(tree.path, "a.txt", "1", "pushed work");
			git(tree.path, "push", "-q", "origin", "HEAD:pr-branch");
			commit(repo, "b.txt", "main moved");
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
			const escalated = async (name: string, setup: (tree: Awaited<ReturnType<typeof writer>>, repo: string) => void) => {
				const { repo, tree } = await pushedFork(name);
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
