import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, test, vi } from "vitest";
import { fakeModel, loadMod } from "../../mod-helpers.ts";

const SERVERS = { memory: { type: "http", url: "http://localhost:9123/mcp" }, other: { type: "http", url: "http://localhost:9124/mcp" } };
const DISTILL_TOOLS = ["get_project_for_path", "search_nodes", "get_entity_with_relations", "add_observations", "create_entities"].map((tool) => `mcp__memory__${tool}`);
const DISTILL = { memoryWatcher: true, memoryWatcherModel: "haiku", memoryDistill: true, memoryDistillBudgetUsd: 2 };
const MAINTENANCE = { maintenanceWatcher: true, watcherModel: "haiku" };
const QUOTE = "you never file the issue";

const dirs: string[] = [];
afterAll(() => dirs.forEach((dir) => fs.rmSync(dir, { recursive: true, force: true })));

const tempDir = () => {
	const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "fai-watchers-")));
	dirs.push(dir);
	return dir;
};

/** A fake `claude` command that prints what it was given, and first ends its parent shell where `STUB_KILL_PARENT` is set. */
const CLAUDE_STUB = `#!/usr/bin/env node
const fs = require("node:fs");
if (process.env.STUB_KILL_PARENT) process.kill(process.ppid, "SIGTERM");
const file = process.argv[process.argv.indexOf("--mcp-config") + 1];
console.log(JSON.stringify({ mcp: JSON.parse(fs.readFileSync(file, "utf8")), mode: fs.statSync(file).mode & 0o777, stdin: fs.readFileSync(0, "utf8") }));
`;

const settle = async () => {
	for (let i = 0; i < 20; i++) await new Promise((resolve) => setImmediate(resolve));
};

/** A started mod session over a real temp HOME, with fake models and a fake `claude` command. */
async function session(config: object, { cwd = "/repo", servers = SERVERS as object, said = "I always want tabs", reply = {} as object, env = {} as Record<string, string>, claudeThrows = false, exited = false } = {}) {
	const home = tempDir();
	fs.writeFileSync(path.join(home, ".claude.json"), JSON.stringify({ mcpServers: servers }));
	const completes: { system: string; prompt: string }[] = [];
	const claude: { argv: string[]; file: string; mcp?: any; mode?: number; stdin?: string }[] = [];
	const stub = path.join(home, "claude");
	fs.writeFileSync(stub, CLAUDE_STUB, { mode: 0o755 });
	const appended: unknown[] = [];
	const messages = [{ role: "user", text: said, toolUses: [] as object[] }, { role: "assistant", text: "ok", toolUses: [] as object[] }];
	const noop = async () => {};
	const runClaude = (argv: string[], stdin?: string) => {
		const file = argv[argv.indexOf("--mcp-config") + 1] ?? "";
		if (claudeThrows) {
			claude.push({ argv, file });
			throw new Error("claude timed out");
		}
		const [command = "", ...rest] = argv.map((each) => (each === "claude" ? stub : each));
		const seen = execFileSync(command, rest, { encoding: "utf8", input: stdin, env: { ...process.env, STUB_KILL_PARENT: exited && command === "sh" ? "1" : "" } });
		claude.push({ argv, file, ...JSON.parse(seen) });
		const text = JSON.stringify({ memory_added: [{ quote: "repo/tabs: wants tabs", confidence: 0.9 }] });
		const result = JSON.stringify({ type: "result", subtype: "success", is_error: false, result: text, total_cost_usd: 0.25, usage: { input_tokens: 10, output_tokens: 5 } });
		const assistant = JSON.stringify({ type: "assistant", message: { role: "assistant", content: [{ type: "text", text }] } });
		return { exitCode: 0, stdout: argv.includes("stream-json") ? `${assistant}\n${result}\n` : result, stderr: "" };
	};
	const $ = {
		tool: { register: noop },
		command: { register: noop },
		fs: {
			read: async (file: string) => (file.endsWith("watchers.json") ? JSON.stringify(config) : fs.readFileSync(file, "utf8")),
			write: async (file: string, text: string) => {
				fs.mkdirSync(path.dirname(file), { recursive: true });
				fs.writeFileSync(file, text);
			},
			exists: async (file: string) => fs.existsSync(file),
		},
		env: { get: async (name: string) => (name === "HOME" ? home : env[name]) },
		process: {
			run: async (argv: string[], { stdin }: { stdin?: string } = {}) => {
				if (argv.includes("claude")) return runClaude(argv, stdin);
				// A gone Claude Code runs no removal of its own.
				if (argv[0] === "rm" && exited) return { exitCode: 0, stdout: "", stderr: "" };
				if (["sh", "bash", "mkdir", "mktemp", "cat", "tee", "rm"].includes(argv[0])) return { exitCode: 0, stdout: execFileSync(argv[0], argv.slice(1), { encoding: "utf8", input: stdin }), stderr: "" };
				return { exitCode: 0, stdout: "[]", stderr: "" };
			},
		},
		session: {
			root: async () => cwd,
			usage: async () => ({ context: { percent: 10 } }),
			messages: async () => messages,
			append: async (entry: unknown) => void appended.push(entry),
		},
		...fakeModel(completes, JSON.stringify(reply)),
	};
	const mod = await loadMod("index.js");
	await Promise.all(mod.fire("session.start", $, {}));
	const turn = async (agentId = "main") => {
		await Promise.all(mod.fire("turn.complete", $, { agentId }));
		await settle();
	};
	const submit = async (text: string) => {
		const [submitted] = await Promise.all(mod.fire("prompt.submit", $, { text, origin: { kind: "composer" } }));
		await settle();
		return ((submitted as any).context ?? []).join("\n") as string;
	};
	const shown = async () => ((await Promise.all(mod.fire("command.run", $, { command: "watcher" })))[0] as any).text as string;
	return { completes, claude, appended, messages, turn, submit, shown };
}

/** The values of a flag that takes a list, up to the next flag. */
const listed = (argv: string[], flag: string) => {
	const rest = argv.slice(argv.indexOf(flag) + 1);
	const end = rest.findIndex((each) => each.startsWith("-"));
	return rest.slice(0, end < 0 ? undefined : end).join(",").split(/[,\s]+/).filter((each) => each.startsWith("mcp__"));
};

const memoryReply = { memory_candidates: [{ quote: "I always want tabs", confidence: 0.9 }] };

test("a user_message watcher runs on each typed prompt of the main session, and not on a subagent's turn", async () => {
	const s = await session({ frustrationWatcher: true, frustrationWatcherModel: "haiku" });
	await s.turn("sub-1");
	assert.equal(s.completes.length, 0);
	await s.submit("no, wrong again");
	await vi.waitFor(() => assert.equal(s.completes.length, 1));
	assert.match(s.completes[0].prompt, /no, wrong again/);
	await s.submit("still wrong");
	await vi.waitFor(() => assert.equal(s.completes.length, 2));
	assert.match(s.completes[1].prompt, /still wrong/);
});

test("maintenance-scope watchers run on a main turn only where maintenance is on", async () => {
	const off = await session(MAINTENANCE);
	await off.turn();
	assert.equal(off.completes.length, 0);
	const on = await session({ ...MAINTENANCE, maintenance: true });
	await on.turn();
	await vi.waitFor(() => assert.equal(on.completes.length, 1));
});

/** A maintenance watcher's turn with one finding, in a session inside or outside the maintenance directory. */
async function maintenanceFinding(inside: boolean) {
	const root = tempDir();
	const maintenanceDir = path.join(root, "maint");
	const maintenanceQueue = path.join(root, "agent", "pi-context", "maintenance-queue.jsonl");
	const cwd = path.join(inside ? maintenanceDir : root, "repo");
	const s = await session({ ...MAINTENANCE, maintenance: true, maintenanceDir, maintenanceQueue }, { cwd, said: QUOTE, reply: { user_complaint: { quote: QUOTE, confidence: 0.9 } } });
	await s.turn();
	return { ...s, cwd, maintenanceQueue };
}

test("outside the maintenance directory, a maintenance finding goes to the queue file and not to the session", async () => {
	const s = await maintenanceFinding(false);
	await vi.waitFor(() => assert.ok(fs.existsSync(s.maintenanceQueue)));
	const queued = fs.readFileSync(s.maintenanceQueue, "utf8").trim().split("\n").map((line) => JSON.parse(line));
	assert.deepEqual(queued.map(({ cwd, kind, quote }) => ({ cwd, kind, quote })), [{ cwd: s.cwd, kind: "user complaint", quote: QUOTE }]);
	assert.ok(queued[0].id);
	assert.ok(!(await s.submit("next")).includes(QUOTE));
	assert.deepEqual(s.appended, []);
});

test("inside the maintenance directory, a maintenance finding reaches the session with the watcher's act line", async () => {
	const s = await maintenanceFinding(true);
	await vi.waitFor(() => assert.equal(s.appended.length, 1));
	const message = JSON.stringify(s.appended[0]);
	assert.ok(message.includes(QUOTE));
	assert.ok(message.includes("MUST create a `task/` entity"));
	assert.ok(!fs.existsSync(s.maintenanceQueue));
});

test("a tool watcher runs as a claude child with only its own MCP servers and tools, capped at its remaining budget", async () => {
	const s = await session(DISTILL, { reply: memoryReply });
	await s.turn();
	await vi.waitFor(() => assert.equal(s.claude.length, 1));
	const [{ argv, mcp, file, mode, stdin }] = s.claude;
	assert.ok(argv.includes("-p"));
	assert.ok(argv.includes("--restricted"));
	assert.ok(!argv.includes("--bare"));
	assert.ok(!argv.join(" ").includes(SERVERS.memory.url));
	assert.equal(mode, 0o600);
	await vi.waitFor(() => assert.ok(!fs.existsSync(file)));
	assert.ok(argv.includes("--strict-mcp-config"));
	assert.equal(argv[argv.indexOf("--tools") + 1], "");
	assert.equal(argv[argv.indexOf("--model") + 1], "haiku");
	assert.deepEqual(mcp.mcpServers, { memory: SERVERS.memory });
	assert.match(stdin ?? "", /I always want tabs/);
	assert.ok(!stdin?.includes("mcpServers"));
	assert.deepEqual(listed(argv, "--allowedTools").sort(), [...DISTILL_TOOLS].sort());
	assert.equal(Number(argv[argv.indexOf("--max-budget-usd") + 1]), 2);
	await settle();
	s.messages.push({ role: "user", text: "I always want tabs", toolUses: [] }, { role: "assistant", text: "ok", toolUses: [] });
	await s.turn();
	await vi.waitFor(() => assert.equal(s.claude.length, 2));
	assert.equal(Number(s.claude[1].argv[s.claude[1].argv.indexOf("--max-budget-usd") + 1]), 1.75);
});

test("a tool watcher's child runs bare where the env holds a login that bare mode reads", async () => {
	const s = await session(DISTILL, { reply: memoryReply, env: { CLAUDE_CODE_USE_BEDROCK: "1" } });
	await s.turn();
	await vi.waitFor(() => assert.equal(s.claude.length, 1));
	assert.ok(s.claude[0].argv.includes("--bare"));
	assert.ok(!s.claude[0].argv.includes("--restricted"));
});

test("the MCP config file of a tool watcher is removed when its child run fails", async () => {
	const s = await session(DISTILL, { reply: memoryReply, claudeThrows: true });
	await s.turn();
	await vi.waitFor(() => assert.equal(s.claude.length, 1));
	await vi.waitFor(() => assert.ok(!fs.existsSync(s.claude[0].file)));
});

test("the MCP config file of a tool watcher is removed when Claude Code exits while its child runs", async () => {
	const s = await session(DISTILL, { reply: memoryReply, exited: true });
	await s.turn();
	await vi.waitFor(() => assert.equal(s.claude.length, 1));
	assert.ok(!fs.existsSync(s.claude[0].file));
});

test("a tool watcher whose server is not in the Claude Code MCP config is skipped with a notice", async () => {
	const s = await session(DISTILL, { reply: memoryReply, servers: { other: SERVERS.other } });
	await s.turn();
	let context = "";
	await vi.waitFor(async () => {
		context += await s.submit("next");
		assert.match(context, /distill/i);
	});
	assert.equal(s.claude.length, 0);
});

test("/watcher lists every loaded watcher, tool watchers with their calls and spend", async () => {
	const s = await session({ ...DISTILL, ...MAINTENANCE, maintenance: true, frustrationWatcher: true, frustrationWatcherModel: "haiku" }, { reply: memoryReply });
	await s.turn();
	await vi.waitFor(async () => assert.match(await s.shown(), /Distill watcher[^\n]*\b1 calls[\s\S]*?0\.25/));
	const shown = await s.shown();
	for (const label of ["Memory watcher", "Frustration watcher", "Maintenance watcher"]) assert.match(shown, new RegExp(label));
});
