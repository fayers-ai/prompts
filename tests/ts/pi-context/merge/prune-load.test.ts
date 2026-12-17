// Fails when the landed-worktree cleanup again spawns git per upstream commit, or starts at session start, as that stalled pi startup.
import assert from "node:assert/strict";
import childProcess, { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test, vi } from "vitest";
import { makeLanding } from "../../../../src/llm_prompts/prompts/pi/extensions/core/landing.js";
import { PRUNE_DELAY_MS, prunePassively, pruneLanded } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, git, newRepo, scratch } from "../../merge-helpers.ts";


/** A repository whose feature branch landed as one squash among `others` more squash commits upstream, and the git calls landedOnUpstream made for it. */
async function gitCalls(others: number) {
	const repo = newRepo();
	const remote = path.join(scratch, `${path.basename(repo)}.git`);
	git(scratch, "init", "-q", "--bare", "-b", "main", remote);
	git(repo, "remote", "add", "origin", remote);
	git(repo, "push", "-q", "-u", "origin", "main");
	git(repo, "switch", "-q", "-c", "feature");
	commit(repo, "a.txt", "a-feature", "add a");
	git(repo, "switch", "-q", "main");
	for (let n = 0; n < others; n++) commit(repo, `o${n}.txt`, "o", `other ${n} (#${n + 100})`);
	commit(repo, "a.txt", "a", "add a (#7)");
	git(repo, "push", "-q", "origin", "main");
	git(repo, "switch", "-q", "feature");
	git(repo, "branch", "-q", "--set-upstream-to=origin/main");
	let calls = 0;
	const landing = makeLanding({
		git: (cwd, args) => new Promise((resolve) => { calls++; execFile("git", args, { cwd }, (error, out) => resolve({ code: error ? 1 : 0, out })); }),
		exists: async (dir) => fs.existsSync(dir),
		homedir: "/home/u",
		removeProvided: async () => ({ code: 0, out: "" }),
	});
	assert.equal(await landing.landedOnUpstream(repo), true);
	return calls;
}

test("landedOnUpstream makes the same number of git calls however many commits landed upstream", async () => {
	assert.equal(await gitCalls(40), await gitCalls(2));
});

test("pi-context does not touch the worktrees root at session_start, only after PRUNE_DELAY_MS", async () => {
	vi.useFakeTimers();
	const root = fs.mkdtempSync(path.join(scratch, "root-"));
	const seen = vi.spyOn(fs, "existsSync");
	try {
		prunePassively(root, scratch);
		await vi.advanceTimersByTimeAsync(PRUNE_DELAY_MS - 1);
		assert.equal(seen.mock.calls.filter(([dir]) => dir === root).length, 0);
		await vi.advanceTimersByTimeAsync(1);
		// The prune lists process directories first, which takes real time where lsof is used (macOS).
		await vi.waitFor(() => assert.ok(seen.mock.calls.some(([dir]) => dir === root)), { timeout: 10_000 });
	} finally {
		seen.mockRestore();
		vi.useRealTimers();
	}
});

test("pi-context runs no git at session_start", async () => {
	const { loadExtension } = await import("../../helpers.ts");
	const ext = await loadExtension("pi-context/index", { ctx: { hasUI: false } });
	ext.ctx.sessionManager = { ...ext.ctx.sessionManager, getEntries: () => [], getBranch: () => [] };
	const spawned = vi.spyOn(childProcess, "spawn");
	try {
		await ext.fire("session_start", { reason: "startup" });
		assert.deepEqual(spawned.mock.calls.filter(([cmd]) => cmd === "git"), []);
	} finally {
		spawned.mockRestore();
	}
});

test("pruneLanded removes nothing when the working directory is not a repository", async () => {
	const root = fs.mkdtempSync(path.join(scratch, "root-"));
	assert.deepEqual(await pruneLanded(root, fs.mkdtempSync(path.join(scratch, "plain-")), 0), []);
});
