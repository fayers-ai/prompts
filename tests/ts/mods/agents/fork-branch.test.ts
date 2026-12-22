import assert from "node:assert/strict";
import { test } from "vitest";
import { commit, git, pushedRepo, subjects } from "../../merge-helpers.ts";
import { load } from "./fork-stub.ts";

const branchOf = (dir: string) => git(dir, "symbolic-ref", "--short", "HEAD");

test("a fork given a new branch starts it from the base, or from the current branch without one", async () => {
	const { repo } = pushedRepo("mod-new-branch");
	git(repo, "switch", "-q", "-c", "stack");
	commit(repo, "stack.txt", "1", "stack work");
	git(repo, "switch", "-q", "main");
	commit(repo, "local.txt", "1", "local only");
	const { spawned, fork } = await load(repo);

	await fork({ name: "stacked", task: "Fix it.", role: "writer", branch: "feature/stacked", base: "stack" });
	await fork({ name: "plain", task: "Fix it.", role: "team", branch: "feature/plain" });

	assert.deepEqual(
		spawned.map(({ cwd }) => [branchOf(cwd), ...subjects(cwd, "-1")]),
		[["feature/stacked", "stack work"], ["feature/plain", "local only"]],
	);
});

test("a fork given a branch already on origin starts from its origin tip, not from the base", async () => {
	const { repo } = pushedRepo("mod-origin-branch");
	git(repo, "switch", "-q", "-c", "feature/pr");
	commit(repo, "pr.txt", "1", "pr work");
	git(repo, "push", "-q", "origin", "feature/pr");
	git(repo, "switch", "-q", "main");
	git(repo, "branch", "-q", "-D", "feature/pr");
	git(repo, "update-ref", "-d", "refs/remotes/origin/feature/pr");
	const { spawned, fork } = await load(repo);

	await fork({ name: "pr", task: "Fix it.", role: "writer", branch: "feature/pr", base: "main" });

	assert.equal(branchOf(spawned[0].cwd), "feature/pr");
	assert.deepEqual(subjects(spawned[0].cwd, "-1"), ["pr work"]);
});

test("a reader fork given a branch is refused with a hint to fork a writer or team", async () => {
	const { spawned, fork } = await load(pushedRepo("mod-reader-branch").repo);

	const refused = JSON.stringify(await fork({ name: "look", task: "Read it.", branch: "feature/look" }));

	assert.equal(spawned.length, 0);
	assert.match(refused, /writer/);
	assert.match(refused, /team/);
});

test("a fork on its own branch ends without landing on the current branch, pushed or not", async () => {
	const { repo } = pushedRepo("mod-own-branch");
	const before = git(repo, "rev-parse", "HEAD");
	const { spawned, appended, fork, finish, list } = await load(repo);
	await fork({ name: "pushed", task: "Fix it.", role: "writer", branch: "feature/pushed" });
	await fork({ name: "kept", task: "Fix it.", role: "writer", branch: "feature/kept" });
	commit(spawned[0].cwd, "pushed.txt", "1", "pushed work");
	git(spawned[0].cwd, "push", "-q", "origin", "feature/pushed");
	commit(spawned[1].cwd, "kept.txt", "1", "kept work");

	await finish("agent1");
	await finish("agent2");

	assert.equal(git(repo, "rev-parse", "HEAD"), before);
	assert.match(appended[0], /^fork pushed landed/);
	const { result } = (await list()) as { result: string };
	assert.match(result, /^pushed \[writer\] done .*\(feature\/pushed\)$/m);
	assert.match(result, /^kept \[writer\] done .*\(feature\/kept\)$/m);
});

test("a fork with no branch that cannot land on a tracked branch is told to give the fork a branch", async () => {
	const { repo } = pushedRepo("mod-tracked-base");
	git(repo, "branch", "-q", "-u", "origin/main");
	const { spawned, appended, fork, finish } = await load(repo);
	await fork({ name: "fix", task: "Fix it.", role: "writer" });
	commit(spawned[0].cwd, "fix.txt", "fixed", "fix the thing");

	await finish("agent1");

	assert.match(appended[0], /^fork fix escalated/);
	assert.match(appended[0], /\bbranch\b/);
});
