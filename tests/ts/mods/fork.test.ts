import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { commit, newRepo, subjects } from "../merge-helpers.ts";
import { loadMod } from "../mod-helpers.ts";

async function load(repo: string) {
	const mod = await loadMod("index.js");
	const spawned: any[] = [];
	const appended: string[] = [];
	const run = (argv: string[], { cwd }: { cwd: string }) =>
		new Promise((resolve) => execFile(argv[0], argv.slice(1), { cwd }, (error, stdout, stderr) => resolve({ exitCode: error ? 1 : 0, stdout, stderr })));
	const $ = {
		tool: { register: async () => {} },
		command: { register: async () => {} },
		ui: { invalidate: () => {} },
		clock: { now: async () => 0 },
		env: { get: async () => "/no/home" },
		config: { list: async () => [] },
		fs: { exists: async (file: string) => fs.existsSync(file) },
		process: { run },
		agent: { spawn: async (request: any) => (spawned.push(request), { model: "m", agentId: `agent${spawned.length}` }) },
		session: {
			root: async () => repo,
			usage: async () => ({ context: {}, promptCache: null }),
			append: async ({ message }: any) => appended.push(message.content.join("")),
		},
	};
	await Promise.all(mod.fire("session.start", $, {}));
	const fork = async (input: object) => (await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__fork", ...input }, async () => ({ result: "unhandled" }))))[0];
	const finish = (agentId: string) => Promise.all(mod.fire("turn.complete", $, { agentId, isAborted: false, reason: "answer" }));
	return { spawned, appended, fork, finish };
}

test("a writer fork works in its own worktree and its commits land on the main checkout when its turn ends", async () => {
	const repo = newRepo();
	const { spawned, appended, fork, finish } = await load(repo);
	await fork({ name: "fix", task: "Fix it.", role: "writer" });
	const dir = spawned[0].cwd;
	assert.notEqual(dir, repo);
	commit(dir, "fix.txt", "fixed", "fix the thing");
	await finish("agent1");
	assert.deepEqual(subjects(repo, "-1"), ["fix the thing"]);
	assert.ok(!fs.existsSync(dir));
	assert.match(appended[0], /fork fix landed/);
	assert.equal(path.basename(path.dirname(dir)), `${path.basename(repo)}-worktrees`);
});

test("a reader fork works in the repository, and nothing lands when its turn ends", async () => {
	const repo = newRepo();
	const { spawned, appended, fork, finish } = await load(repo);
	await fork({ name: "look", task: "Read it." });
	assert.equal(spawned[0].cwd, repo);
	await finish("agent1");
	assert.deepEqual(appended, []);
});
