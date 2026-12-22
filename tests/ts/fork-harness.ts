import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeEach } from "vitest";
import { eventually, noopLlmPrompts, tempDir, useEnv } from "./helpers.ts";
import { isLive, registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { childrenExited } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/runner.ts";
import { Background } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork, type Summarize } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

export const user = (id: string) => ({ type: "message", id, message: { role: "user", content: id } });
export const assistantCalling = (id: string, ...calls: string[]) => ({ type: "message", id, message: { role: "assistant", content: calls.map((call) => ({ type: "toolCall", id: call })) } });
export const result = (id: string, call: string) => ({ type: "message", id, message: { role: "toolResult", toolCallId: call } });
export const STUB = path.join(import.meta.dirname, "fixtures/fork-stub.mjs");
export const agentDir = fs.realpathSync(tempDir("pi-context-fork"));
afterAll(async () => {
	await childrenExited();
	fs.rmSync(agentDir, { recursive: true });
});
const noopBin = noopLlmPrompts(agentDir);
useEnv({ PATH: `${noopBin}${path.delimiter}${process.env.PATH}`, PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_STATE_DIR: undefined, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined, STUB_STOP_WAIT_MS: "0", STUB_LOG_WAIT_MS: "20" });
export const state = { settings: {} as object, mainContext: 1000, leadModel: "mod" };
export const MODEL_COSTS: Record<string, { input: number; cacheRead: number; cacheWrite: number }> = { mod: { input: 3, cacheRead: 0.3, cacheWrite: 3.75 }, cheap: { input: 0.01, cacheRead: 0.001, cacheWrite: 0.0125 }, nowrite: { input: 1, cacheRead: 1, cacheWrite: 0 }, noread: { input: 1, cacheRead: 0, cacheWrite: 0 }, unpriced: undefined as never, dear: { input: 1000, cacheRead: 100, cacheWrite: 1250 } };
afterEach(() => Object.assign(state, { settings: {}, mainContext: 1000, leadModel: "mod" }));
export const FORKS_FILE = path.join(agentDir, "pi-context", "forks.json");
export const limit = (maxLive: unknown, maxReaders = maxLive) => (fs.mkdirSync(path.dirname(FORKS_FILE), { recursive: true }), fs.writeFileSync(FORKS_FILE, JSON.stringify({ maxLive, maxReaders, requireTier: false })));
/** The harness starts tierless writer forks, so the tier refusal is off unless a test turns it on in forks.json. */
export const writeForks = (forks: object) => (fs.mkdirSync(path.dirname(FORKS_FILE), { recursive: true }), fs.writeFileSync(FORKS_FILE, JSON.stringify({ requireTier: false, ...forks })));
beforeEach(() => writeForks({}));
afterEach(() => fs.rmSync(FORKS_FILE, { force: true }));

export const branch = [user("u1"), assistantCalling("a1", "c1"), result("r1", "c1"), assistantCalling("a2", "call-id")];
export const forkDirs = () => fs.readdirSync(path.join(agentDir, "pi-context"), { recursive: true });

export const MAIN_TOOLS = [{ name: "mcp__semble__search", description: "d", parameters: {}, exposure: "codemode" }, { name: "read", description: "r", parameters: {}, exposure: "direct" }];

export const reads: string[] = [];
/** What pi's read tool returns: at most 2000 lines, from the 1-based `offset`, with a note naming the next offset when it stops early. */
export function readLikePi(text: string, offset = 1, limit?: number): string {
	const lines = text.split("\n");
	const count = Math.min(limit ?? Infinity, 2000);
	const shown = lines.slice(offset - 1, offset - 1 + count);
	const next = offset + shown.length;
	if (next > lines.length) return shown.join("\n");
	return `${shown.join("\n")}\n\n[Showing lines ${offset}-${next - 1} of ${lines.length}. Use offset=${next} to continue.]`;
}
export let deniedReads: string[] = [];

export { eventually };

/** Waits until the fork stub logs in the `modes` file that the child of run `id` started in fork `mode`, and fails if it never does. */
export const childStarted = async (modes: string, id: string, mode = "warm") => {
	const started = () => fs.existsSync(modes) && fs.readFileSync(modes, "utf8").split("\n").includes(`${id} ${mode}`);
	await eventually(started);
	assert.ok(started(), `the child of ${id} never started in ${mode} mode`);
};

export async function withLongRetention<T>(run: () => Promise<T>): Promise<T> {
	const retention = process.env.PI_CACHE_RETENTION;
	process.env.PI_CACHE_RETENTION = "long";
	try {
		return await run();
	} finally {
		if (retention === undefined) delete process.env.PI_CACHE_RETENTION;
		else process.env.PI_CACHE_RETENTION = retention;
	}
}

export const SETTLE_MS = 60_000;

/** Waits for the runs a start result names, then gives their reply as a result. */
export async function settle(started: any, appended: unknown[][], sent: any[][]): Promise<any> {
	if (started instanceof Error) return started;
	const latest = (name: string) => registryOf().all().filter((run) => run.name === name).at(-1);
	const names = [started.details.name, ...(started.details.tasks ?? [])];
	const finished = () => names.every((name) => latest(name) && !isLive(latest(name)!));
	await eventually(finished, SETTLE_MS);
	assert.ok(finished(), `the runs ${names.join(", ")} did not finish within ${SETTLE_MS} ms`);
	const run = latest(started.details.name)!;
	const text = (appended.find(([type, entry]) => type === "result-cap" && (entry as any).ref === run.ref)?.[1] as any)?.text ?? "";
	const digest = sent.map(([message]) => message.content).filter((content: string) => content.startsWith(`[fork ${run.name} `)).join("\n");
	return { content: [{ type: "text", text }], details: { ...started.details, ...run, digest } };
}

/** Restores the registry from records that still show its lost runs live, as a session start does from the runs its last session saved. */
export const reopen = () => registryOf().restore(registryOf().all().map((run) => (run.state === "lost" ? { ...run, state: "running" as const } : run)));

export async function start(params: Record<string, unknown>, cwd = process.cwd(), main = { activeTools: ["read", "codemode"], allTools: MAIN_TOOLS }, appendEntry?: () => void, contextTokens?: number, summarize: Summarize = async () => "SUMMARY OF MAIN", signal?: AbortSignal) {
	const tools: Record<string, any> = {};
	const appended: unknown[][] = [];
	const sent: any[][] = [];
	const handlers: Record<string, (...args: any[]) => unknown> = {};
	const pi = {
		on: (event: string, handler: (...args: any[]) => unknown) => (handlers[event] = handler),
		registerTool: (tool: any) => (tools[tool.name] = tool),
		appendEntry: appendEntry ?? ((...args: unknown[]) => appended.push(args)),
		sendMessage: (...args: unknown[]) => sent.push(args),
		getThinkingLevel: () => "high",
		getSettings: () => state.settings,
		getActiveTools: () => main.activeTools,
		getAllTools: () => main.allTools,
	} as any;
	const background = new Background(pi);
	registerFork(pi, [process.execPath, STUB], background, summarize);
	const ctx = {
		cwd,
		isIdle: () => true,
		tools: [],
		getSystemPrompt: () => "<mcp_servers>\nsemble (codemode)\n</mcp_servers>",
		executeTool: async (name: string, args: any) => {
			if (name !== "read") return { result: { content: [{ type: "text", text: `ran ${name} ${JSON.stringify(args)}` }], details: {} }, isError: false };
			reads.push(args.path);
			if (deniedReads.some((denied) => args.path.includes(denied))) return { result: { content: [{ type: "text", text: "blocked by permission rules" }], details: {} }, isError: true };
			const text = fs.readFileSync(args.path, "utf8");
			if (text.startsWith("CAPPED")) return { result: { content: [{ type: "text", text: "[capped: 99999 chars, ref rc-x; result_fetch({ref, offset?, limit?, pattern?})]" }], details: {} }, isError: false };
			if (text.startsWith("IMAGE")) return { result: { content: [{ type: "image", data: "", mimeType: "image/png" }], details: {} }, isError: false };
			return { result: { content: [{ type: "text", text: readLikePi(text, args.offset, args.limit) }], details: {} }, isError: false };
		},
		model: { provider: "prov", id: state.leadModel, cost: MODEL_COSTS[state.leadModel] },
		modelRegistry: { find: (_provider: string, id: string) => ({ contextWindow: 200_000, cost: MODEL_COSTS[id] }), getAvailable: () => ["claude-sonnet-4-6", "claude-sonnet-5-5", "claude-opus-4-1", "gpt-5"].map((id) => ({ provider: "prov", id })) },
		getContextUsage: () => ({ tokens: contextTokens ?? state.mainContext, contextWindow: 200_000, percent: 0 }),
		sessionManager: { getBranch: () => branch, getHeader: () => ({ type: "session", version: 3, id: "main-id", timestamp: "t", cwd }), getSessionId: () => "main-id", getEntries: () => appended.map(([customType, data]) => ({ type: "custom", customType, data })) },
	};
	const execute = tools.fork.execute;
	tools.fork = { ...tools.fork, execute: async (...args: unknown[]) => settle(await execute(...args), appended, sent) };
	return { tool: await execute("call-id", params, signal, undefined, ctx).catch((error: Error) => error), appended, sent, tools, background, ctx, handlers, begin: async (event: { reason: string }, sessionCtx: unknown) => { await handlers.session_start(event, sessionCtx); const result = (await handlers.before_agent_start({ messageType: "user", prompt: "go" }, sessionCtx)) as any; if (result?.message) sent.push([result.message]); }, launch: (more: Record<string, unknown>, id = `call-${randomUUID()}`) => execute(id, more, undefined, undefined, ctx) };
}

export async function fork(...args: Parameters<typeof start>) {
	const started = await start(...args);
	return { ...started, tool: await settle(started.tool, started.appended, started.sent) };
}


/** Clears the registry and stubs before each fork tool test. */
export function resetForks() {
	registryOf().restore([]);
	fs.rmSync(path.join(agentDir, "pi-context", "stubs"), { recursive: true, force: true });
}
