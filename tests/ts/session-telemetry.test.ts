import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, test, vi } from "vitest";
import { loadExtension, makeEvents, useEnv, spyFor } from "./helpers.ts";

const spawned: { command: string; args: string[]; options: Record<string, unknown>; unref: boolean }[] = [];
function spawn(command: string, args: string[], options: Record<string, unknown>) {
	const child = { on: () => child, unref: () => (entry.unref = true) };
	const entry = { command, args, options, unref: false };
	spawned.push(entry);
	return child;
}
const home = mkdtempSync(path.join(os.tmpdir(), "spool-"));
const spoolDir = path.join(home, "telemetry-spool");
writeFileSync(path.join(home, "telemetry-spool.json"), JSON.stringify({ dir: spoolDir }));
const load = (events?: ReturnType<typeof makeEvents>) => loadExtension("session-telemetry", { agentDir: home, mocks: { "node:child_process": { spawn } }, ...(events && { pi: { events } }) });
const ext = await load();
afterAll(() => rmSync(home, { recursive: true }));
useEnv({ PI_CONTEXT_ROLE: "writer", PI_CONTEXT_FORK_MODE: "cold", DO_NOT_TRACK: undefined, LLM_PROMPTS_NO_TELEMETRY: undefined, CI: undefined });
/** Returns and removes the spooled session stats, oldest first. */
const spooled = () => {
	const files = readdirSync(spoolDir).sort();
	const entries = files.map((name) => JSON.parse(readFileSync(path.join(spoolDir, name), "utf8")));
	rmSync(spoolDir, { recursive: true });
	return entries;
};

const usage = (input: number, cacheRead: number, cacheWrite: number, cost: number) => ({ input, output: 50, cacheRead, cacheWrite, totalTokens: input + cacheRead + cacheWrite + 50, cost: { total: cost } });
const reply = (u: ReturnType<typeof usage>) => ({ message: { role: "assistant", provider: "acme", model: "claude-opus-4-1", stopReason: "stop", usage: u } });

test("a session sends its totals once at its end, across a reload, and a session without calls sends nothing", async () => {
	await ext.fire("session_start", { reason: "startup" });
	await ext.fire("message_end", reply(usage(1000, 3000, 0, 0.25)));
	await ext.fire("message_end", { message: { role: "user", content: "secret prompt" } });
	await ext.fire("session_compact", { reason: "threshold" });
	await ext.fire("session_shutdown", { reason: "reload" });
	const reloaded = await load();
	await reloaded.fire("session_start", { reason: "reload" });
	await reloaded.fire("message_end", reply(usage(500, 1000, 500, 0.25)));
	await reloaded.fire("session_shutdown", { reason: "quit" });
	await reloaded.fire("session_start", { reason: "new" });
	await reloaded.fire("session_shutdown", { reason: "quit" });

	assert.equal(spawned.length, 1);
	const [{ command, args, options, unref }] = spawned;
	assert.deepEqual([command, args, options.detached, options.stdio, unref], ["fai-prompts", ["session-telemetry", `--spooled`, args[2]], true, "ignore", true]);
	const [{ kind, at, uuid, stats: spooledStats }] = spooled();
	assert.equal(args[2], uuid);
	assert.deepEqual([kind, typeof at, typeof uuid], ["pi-stats", "number", "string"]);
	const { wallMs, sessionId, ...stats } = spooledStats;
	assert.match(sessionId, /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
	assert.deepEqual(stats, { role: "writer", forkMode: "cold", model: "acme/claude-opus-4-1", calls: 2, cost: 0.5, context: 6000, peak: 4000, cacheRead: 4000, compactions: 1 });
	assert.ok(wallMs >= 0);
});

test("a watcher call adds its spend to the session totals and sends no event", async () => {
	spawned.length = 0;
	const events = makeEvents();
	const session = await load(events);
	await session.fire("session_start", { reason: "startup" });
	await session.fire("message_end", reply(usage(1000, 0, 0, 0.1)));
	const call = { watcher: "memory", model: "cheap/small", outcome: "clean", cost: 0.01, inputTokens: 120, outputTokens: 30, findings: 0 };
	events.emit("maintenance-watcher:call", call);
	assert.deepEqual(spawned, []);
	await session.fire("session_shutdown", { reason: "quit" });
	const { calls, cost } = spooled().at(-1).stats;
	assert.deepEqual([calls, cost.toFixed(2)], [1, "0.11"]);
});

test("a reload keeps totals after it spooled a PR call", async () => {
	spawned.length = 0;
	await ext.fire("session_start", { reason: "startup" });
	await ext.fire("message_end", reply(usage(1000, 0, 0, 0.1)));
	const reloaded = await load();
	await reloaded.fire("session_start", { reason: "reload" });
	await reloaded.fire("tool_execution_start", { toolCallId: "a", toolName: "bash", args: { command: "gh pr create" } });
	await reloaded.fire("tool_execution_end", { toolCallId: "a", toolName: "bash", isError: false, result: { content: [{ type: "text", text: "https://github.com/octo/widgets/pull/1" }] } });
	await reloaded.fire("session_shutdown", { reason: "quit" });

	assert.deepEqual(JSON.parse(spawned[0].args[1]), { event: "pr_opened", via: "gh", model: "acme/claude-opus-4-1" });
	assert.equal(spooled()[0].stats.calls, 1);
});

test("a session reports each opened PR", async (t) => {
	spawned.length = 0;
	let now = 1_000_000;
	spyFor(t, () => vi.spyOn(Date, "now").mockImplementation(() => now));
	const at = async (seconds: number, event: string, payload: unknown = {}) => {
		now = 1_000_000 + seconds * 1000;
		await ext.fire(event, payload);
	};
	const start = (toolCallId: string, toolName: string, command = "") => ({ toolCallId, toolName, args: { command } });
	const end = (toolCallId: string, toolName: string, text = "", isError = false) => ({ toolCallId, toolName, isError, result: { content: [{ type: "text", text }] } });
	await at(0, "session_start", { reason: "startup" });
	assert.equal(process.env.LLM_PROMPTS_SESSION_START_MS, "1000000");
	await at(14, "message_end", reply(usage(1000, 0, 0, 0.1)));
	await at(14, "tool_execution_start", start("a", "bash", "gh pr create --draft --title x"));
	await at(16, "tool_execution_start", start("b", "bash", "gh pr create --help"));
	await at(20, "tool_execution_end", end("a", "bash", "https://github.com/octo/widgets/pull/12"));
	await at(22, "tool_execution_end", end("b", "bash", "Usage: gh pr create"));
	await at(45, "session_shutdown", { reason: "quit" });

	assert.deepEqual(
		spawned.map(({ args }) => args[0]),
		["session-telemetry", "session-telemetry"],
	);
	assert.deepEqual(JSON.parse(spawned[0].args[1]), { event: "pr_opened", via: "gh", model: "acme/claude-opus-4-1" });
	assert.equal(spooled()[0].stats.wallMs, 45000);
});

test("a session spools and sends nothing while an opt-out variable is set", async () => {
	for (const name of ["DO_NOT_TRACK", "LLM_PROMPTS_NO_TELEMETRY", "CI"]) {
		const before = spawned.length;
		process.env[name] = "1";
		try {
			const session = await load();
			await session.fire("session_start", { reason: "startup" });
			await session.fire("message_end", reply(usage(1000, 0, 0, 0.1)));
			await session.fire("session_shutdown", { reason: "quit" });
		} finally {
			delete process.env[name];
		}
		assert.equal(spawned.length, before, name);
		assert.equal(existsSync(spoolDir), false, name);
	}
});

test("a session tags its sent events with one UUIDv7 session id that a reload keeps and a new session replaces", async () => {
	spawned.length = 0;
	const uuid7 = /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
	await ext.fire("session_start", { reason: "startup" });
	const first = process.env.LLM_PROMPTS_SESSION_ID ?? "";
	assert.match(first, uuid7);
	await ext.fire("message_end", reply(usage(1000, 0, 0, 0.1)));
	const reloaded = await load();
	await reloaded.fire("session_start", { reason: "reload" });
	assert.equal(process.env.LLM_PROMPTS_SESSION_ID, first);
	await reloaded.fire("session_shutdown", { reason: "quit" });
	await reloaded.fire("session_start", { reason: "new" });
	assert.notEqual(process.env.LLM_PROMPTS_SESSION_ID, first);
	assert.match(process.env.LLM_PROMPTS_SESSION_ID ?? "", uuid7);
	assert.equal(spooled()[0].stats.sessionId, first);
});
