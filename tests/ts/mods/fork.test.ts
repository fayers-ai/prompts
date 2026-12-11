import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { commit, newRepo, subjects } from "../merge-helpers.ts";
import { loadMod } from "../mod-helpers.ts";

async function load(repo: string) {
	const mod = await loadMod("index.js");
	const spawned: any[] = [];
	const appended: string[] = [];
	const sent: any[] = [];
	const run = (argv: string[], { cwd }: { cwd: string }) =>
		new Promise((resolve) => execFile(argv[0], argv.slice(1), { cwd }, (error, stdout, stderr) => resolve({ exitCode: error ? 1 : 0, stdout, stderr })));
	const $ = {
		tool: { register: async () => {} },
		command: { register: async () => {} },
		ui: { invalidate: () => {} },
		clock: { now: async () => 0 },
		env: { get: async () => "/no/home" },
		config: { list: async () => [] },
		fs: { exists: async (file: string) => fs.existsSync(file), read: async () => { throw new Error("no file"); } },
		process: { run },
		agent: { spawn: async (request: any) => (spawned.push(request), { model: "m", agentId: `agent${spawned.length}` }) },
		session: {
			root: async () => repo,
			usage: async () => ({ context: {}, promptCache: null }),
			append: async ({ message }: any) => {
				if (!message.content.every((block: any) => block?.type === "text" && typeof block.text === "string")) throw new Error("$.session.append takes content as an array of text blocks");
				appended.push(message.content.map((block: any) => block.text).join(""));
			},
			send: async (request: any) => (sent.push(request), { isDelivered: true }),
		},
	};
	await Promise.all(mod.fire("session.start", $, {}));
	const use = async (event: object) => (await Promise.all(mod.fire("tool.call", $, event, async () => ({ result: "unhandled" }))))[0];
	const call = (tool: string, input: object) => use({ tool: `mcp__fai__${tool}`, ...input });
	const fork = (input: object) => call("fork", input);
	const resume = (input: object) => call("fork_resume", input);
	const finish = (agentId: string, answer = "done") => Promise.all(mod.fire("turn.complete", $, { agentId, answer, isAborted: false, reason: "answer" }));
	const list = async () => (await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__fork_list" }))).at(-1);
	return { plugin: mod.plugin, spawned, appended, sent, use, fork, resume, finish, list };
}

test("a writer fork works in its own worktree and its commits land on the main checkout when its turn ends", async () => {
	const repo = newRepo();
	const { spawned, appended, fork, finish } = await load(repo);
	await fork({ name: "fix", task: "Fix it.", role: "writer" });
	const dir = spawned[0].cwd;
	assert.notEqual(dir, repo);
	commit(dir, "fix.txt", "fixed", "fix the thing");
	await finish("agent1", "Fixed it.");
	assert.deepEqual(subjects(repo, "-1"), ["fix the thing"]);
	assert.ok(!fs.existsSync(dir));
	assert.match(appended[0], /^fork fix landed .*\n\nFixed it\.$/s);
	assert.equal(path.basename(path.dirname(dir)), `${path.basename(repo)}-worktrees`);
});

test("a resumed fork shows as live with its new task", async () => {
	const repo = newRepo();
	const { plugin, fork, resume, finish } = await load(repo);
	const { forkTasks } = await import(pathToFileURL(path.join(plugin, "hooks/agents/fork.js")).href);
	await fork({ name: "look", task: "Read it." });
	await finish("agent1");
	assert.deepEqual(forkTasks(), []);
	await resume({ name: "look", task: "Read more." });
	assert.deepEqual(forkTasks(), [{ name: "look", task: "Read more." }]);
});

test("a reader fork works in the repository, and its answer arrives as a note when its turn ends", async () => {
	const repo = newRepo();
	const { spawned, appended, fork, finish } = await load(repo);
	await fork({ name: "look", task: "Read it." });
	assert.equal(spawned[0].cwd, repo);
	await finish("agent1", "It says hello.");
	assert.deepEqual(appended, ["fork look done: It says hello."]);
});

test("a resumed writer gets the new task and its worktree back, and its next commits land too", async () => {
	const repo = newRepo();
	const { spawned, appended, sent, fork, resume, finish } = await load(repo);
	await fork({ name: "fix", task: "Fix it.", role: "writer" });
	const dir = spawned[0].cwd;
	commit(dir, "fix.txt", "fixed", "fix the thing");
	await finish("agent1");
	await resume({ name: "fix", task: "Fix more." });
	assert.deepEqual(sent, [{ to: { agentId: "agent1" }, text: "Fix more." }]);
	commit(dir, "more.txt", "more", "fix more");
	await finish("agent1");
	assert.deepEqual(subjects(repo, "-2"), ["fix more", "fix the thing"]);
	assert.match(appended[1], /fork fix landed/);
});

test("a reader fork may not edit files, while the main session and its other tools may", async () => {
	const { spawned, use, fork } = await load(newRepo());
	await fork({ name: "look", task: "Read it." });
	assert.equal(spawned[0].subagentType, "fai:reader");
	const reader = fs.readFileSync(new URL("../../../src/llm_prompts/prompts/claude-code/mods/fai/agents/reader.md", import.meta.url), "utf8");
	assert.match(reader, /^name: reader$/m);
	assert.match(reader, /^disallowedTools: .*\bWrite\b/m);
	assert.match((await use({ tool: "Write", file_path: "x", agentId: "agent1" })).deny, /role reader may not use Write/);
	assert.match((await use({ tool: "mcp__memory__write_note", agentId: "agent1" })).deny, /role reader may not use/);
	assert.equal((await use({ tool: "Read", file_path: "x", agentId: "agent1" })).result, "unhandled");
	assert.equal((await use({ tool: "Write", file_path: "x" })).result, "unhandled");
});

test("fork_list shows each fork's role and state, and a writer's worktree and branch", async () => {
	const repo = newRepo();
	const { spawned, fork, finish, list } = await load(repo);
	assert.deepEqual(await list(), { result: "no forks" });
	await fork({ name: "look", task: "Read it." });
	await fork({ name: "fix", task: "Fix it.", role: "writer" });
	await finish("agent1");
	assert.deepEqual(await list(), { result: `look [reader] done\nfix [writer] running \u00b7 ${spawned[1].cwd} (fork/fix)` });
});
