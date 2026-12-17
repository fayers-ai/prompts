import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "vitest";
import { createWorktree, pruneLanded } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, git, newRepo, scratch } from "../../merge-helpers.ts";

let roots = 0;
const newRoot = () => path.join(scratch, `landed-worktrees-${roots++}`);

/** A repository with an origin remote at main, and a clone that merges onto origin's main. */
function remoteRepo() {
	const repo = newRepo();
	const remote = path.join(scratch, `${path.basename(repo)}.git`);
	git(scratch, "init", "-q", "--bare", "-b", "main", remote);
	git(repo, "remote", "add", "origin", remote);
	git(repo, "push", "-q", "origin", "main");
	const merger = path.join(scratch, `${path.basename(repo)}-merger`);
	git(scratch, "clone", "-q", remote, merger);
	return { repo, merger };
}

/** Squash-merges `files` onto origin's main with the subject `subject (#n)`. */
function squash(merger: string, subject: string, files: Record<string, string>, n = 7) {
	git(merger, "pull", "-q", "--rebase");
	for (const [file, text] of Object.entries(files)) fs.writeFileSync(path.join(merger, file), text);
	git(merger, "add", ...Object.keys(files));
	git(merger, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", `${subject} (#${n})`);
	git(merger, "push", "-q", "origin", "HEAD:main");
}

const kept = async (repo: string, root: string, name: string) => createWorktree(repo, root, name);

test("pruneLanded removes kept worktrees whose commits landed on origin/main by squash, and keeps the rest", async () => {
	const { repo, merger } = remoteRepo();
	const root = newRoot();
	const single = await kept(repo, root, "single");
	commit(single.path, "a.txt", "a", "add a");
	squash(merger, "add a", { "a.txt": "a" }, 7);
	const several = await kept(repo, root, "several");
	commit(several.path, "b.txt", "b", "add b");
	commit(several.path, "c.txt", "c", "add c");
	squash(merger, "add b", { "b.txt": "b", "c.txt": "c" }, 8);
	const dirty = await kept(repo, root, "dirty");
	commit(dirty.path, "d.txt", "d", "add d");
	squash(merger, "add d", { "d.txt": "d" }, 9);
	fs.writeFileSync(path.join(dirty.path, "notes.txt"), "x");
	const extra = await kept(repo, root, "extra");
	commit(extra.path, "e.txt", "e", "add e");
	commit(extra.path, "f.txt", "f", "add f");
	squash(merger, "add e", { "e.txt": "e" }, 10);
	const fresh = await kept(repo, root, "fresh");
	const busy = await kept(repo, root, "busy");
	commit(busy.path, "g.txt", "g", "add g");
	squash(merger, "add g", { "g.txt": "g" }, 11);
	const worker = spawn(process.execPath, ["-e", "setTimeout(() => {}, 60000)"], { cwd: busy.path, stdio: "ignore" });
	try {
		const removed = await pruneLanded(root);
		assert.deepEqual(removed.sort(), [single.path, several.path].sort());
	} finally {
		worker.kill();
	}
	for (const tree of [single, several]) {
		assert.ok(!fs.existsSync(tree.path), tree.branch);
		assert.equal(git(repo, "branch", "--list", tree.branch), "", tree.branch);
	}
	for (const tree of [dirty, extra, fresh, busy]) {
		assert.ok(fs.existsSync(tree.path), tree.branch);
		assert.notEqual(git(repo, "branch", "--list", tree.branch), "", tree.branch);
	}
});

test("pruneLanded keeps a worktree whose commit came after a squash merge with its subject", async () => {
	const { repo, merger } = remoteRepo();
	const root = newRoot();
	squash(merger, "add a", { "a.txt": "a" });
	const later = await kept(repo, root, "later");
	const at = Number(git(merger, "log", "-1", "--format=%ct")) + 60;
	fs.writeFileSync(path.join(later.path, "a.txt"), "again");
	git(later.path, "add", "a.txt");
	execFileSync("git", ["commit", "-q", "-m", "add a"], { cwd: later.path, env: { ...process.env, GIT_COMMITTER_DATE: `@${at}` } });
	assert.deepEqual(await pruneLanded(root), []);
	assert.ok(fs.existsSync(later.path));
});

test("pruneLanded with a working directory prunes only that repository's worktrees", async () => {
	const [first, second] = [remoteRepo(), remoteRepo()];
	const root = newRoot();
	const trees = [];
	for (const [repo, merger] of [[first.repo, first.merger], [second.repo, second.merger]]) {
		const tree = await kept(repo, root, "work");
		commit(tree.path, "a.txt", "a", "add a");
		squash(merger, "add a", { "a.txt": "a" });
		trees.push(tree);
	}
	assert.deepEqual(await pruneLanded(root, first.repo, 0), [trees[0].path]);
	assert.ok(fs.existsSync(trees[1].path));
});
