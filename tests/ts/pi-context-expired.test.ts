import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterAll, afterEach, test } from "vitest";
import { tempDir, useEnv } from "./helpers.ts";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { Background } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

const STUB = path.join(import.meta.dirname, "fixtures/fork-stub.mjs");
const agentDir = fs.realpathSync(tempDir("pi-context-expired"));
afterAll(() => fs.rmSync(agentDir, { recursive: true }));
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined, PI_CACHE_RETENTION: undefined });
const forksFile = path.join(agentDir, "pi-context", "forks.json");
afterEach(() => fs.rmSync(forksFile, { force: true }));

const message = (id: string, role: string, content: unknown, timestamp?: string) => ({ type: "message", id, timestamp, message: { role, content } });
const hour = 60 * 60_000;

const harness = (leadAge: number) => {
	const sent: any[][] = [];
	const appended: unknown[][] = [];
	const handlers: Record<string, (...args: any[]) => unknown> = {};
	const tools: Record<string, any> = {};
	const pi = { on: (event: string, handler: (...args: any[]) => unknown) => (handlers[event] = handler), registerTool: (tool: any) => (tools[tool.name] = tool), appendEntry: (...args: unknown[]) => appended.push(args), sendMessage: (...args: unknown[]) => sent.push(args), getThinkingLevel: () => "high", getSettings: () => ({}), getActiveTools: () => ["read"], getAllTools: () => [{ name: "read", description: "r", parameters: {}, exposure: "direct" }] } as any;
	const background = new Background(pi);
	registerFork(pi, [process.execPath, STUB], background, async () => "SUMMARY");
	const branch = [message("u1", "user", "u1"), message("a1", "assistant", [{ type: "toolCall", id: "c1" }], new Date(Date.now() - leadAge).toISOString()), message("r1", "toolResult", "r1"), message("a2", "assistant", [{ type: "toolCall", id: "call-id" }], new Date(Date.now() - leadAge).toISOString())];
	const ctx = { cwd: process.cwd(), isIdle: () => true, tools: [], getSystemPrompt: () => "", executeTool: async () => ({ result: { content: [], details: {} }, isError: false }), model: { provider: "prov", id: "mod", cost: { input: 3, cacheRead: 0.3, cacheWrite: 3.75 } }, modelRegistry: { find: () => ({ contextWindow: 200_000, cost: { input: 3, cacheRead: 0.3, cacheWrite: 3.75 } }) }, getContextUsage: () => ({ tokens: 1000, contextWindow: 200_000, percent: 0 }), sessionManager: { getBranch: () => branch, getHeader: () => ({ type: "session", version: 3, id: "main-id", timestamp: "t", cwd: process.cwd() }), getSessionId: () => "main-id", getEntries: () => [] } };
	return { sent, appended, handlers, tools, pi, background, ctx };
};

for (const [title, leadAge, mode, note, reload] of [["re-seeds from the lead", 0, "warm", "re-seeded from the lead", false], ["starts cold when the lead's cache expired too", 2 * hour, "cold", "started cold on a summary", false], ["after a reload, using its original queue time", 0, "warm", "re-seeded from the lead", true], ["after a reload, with MCP access", 2 * hour, "cold", "started cold on a summary", true]] as const) {
	test(`a queued warm fork whose cache expired ${title}, and says so in its result line`, async () => {
		fs.mkdirSync(path.dirname(forksFile), { recursive: true });
		fs.writeFileSync(forksFile, JSON.stringify({ maxLive: 1, maxReaders: 1 }));
		const modes = path.join(agentDir, `${mode}${reload}.log`);
		const gate = path.join(agentDir, `gate-${mode}${reload}`);
		process.env.STUB_MODES = modes;
		const { sent, handlers, tools, pi, background, ctx } = harness(leadAge);
		try {
			registryOf().restore([]);
			await tools.fork.execute("c1", { task: `STUB_GATE:${gate}`, name: "holder" }, undefined, undefined, ctx);
			await tools.fork.execute("c2", { task: "STUB_REPORT", name: "late" }, undefined, undefined, ctx);
			const late = registryOf().all().find((run) => run.name === "late")!;
			registryOf().update(late.id, { queuedAt: Date.now() - 2 * hour });
			fs.writeFileSync(gate, "");
			if (reload) {
				await background.shutdown();
				sent.length = 0;
				registryOf().restore(registryOf().all().map((run) => (run.state === "lost" ? { ...run, state: "running" as const } : run)));
				registerFork(pi, [process.execPath, STUB], new Background(pi), async () => "SUMMARY");
				await handlers.session_start({ reason: "reload" }, ctx);
				await handlers.before_agent_start({ messageType: "user", prompt: "go" }, ctx);
			}
			for (let i = 0; registryOf().all().find((run) => run.name === "late")?.state !== "done" && i < 500; i++) await new Promise((resolve) => setTimeout(resolve, 10));
			assert.ok(fs.readFileSync(modes, "utf8").split("\n").includes(`${late.id} ${mode}`));
			if (mode === "cold") assert.ok(JSON.parse(fs.readFileSync(path.join(late.files!, "handshake.json"), "utf8")).bridge);
			assert.match(sent.at(-1)![0].content, new RegExp(`\\[queued 120m: cache expired, ${note}\\]`));
		} finally {
			delete process.env.STUB_MODES;
		}
	});
}

const finishedFork = async (tools: Record<string, any>, ctx: any, context: number, lastRequestAt: number) => {
	await tools.fork.execute("c0", { task: "STUB_REPORT", name: "old" }, undefined, undefined, ctx);
	for (let i = 0; registryOf().all().find((run) => run.name === "old")?.state !== "done" && i < 500; i++) await new Promise((resolve) => setTimeout(resolve, 10));
	const old = registryOf().all().find((run) => run.name === "old")!;
	registryOf().update(old.id, { context, lastRequestAt });
	return old;
};

test("a queued resume whose cache expired while it waited starts cold on a summary", async () => {
	fs.mkdirSync(path.dirname(forksFile), { recursive: true });
	fs.writeFileSync(forksFile, JSON.stringify({ maxLive: 1, maxReaders: 1 }));
	const gate = path.join(agentDir, "gate-resume-cold");
	const { sent, tools, ctx } = harness(0);
	registryOf().restore([]);
	const old = await finishedFork(tools, ctx, 30_000, Date.now());
	await tools.fork.execute("c1", { task: `STUB_GATE:${gate}`, name: "holder" }, undefined, undefined, ctx);
	await tools.fork_resume.execute("c2", { name: "old", task: "STUB_REPORT" }, undefined, undefined, ctx);
	registryOf().update(old.id, { lastRequestAt: Date.now() - 2 * hour });
	fs.writeFileSync(gate, "");
	for (let i = 0; registryOf().get(old.id)?.state !== "done" && i < 500; i++) await new Promise((resolve) => setTimeout(resolve, 10));
	assert.match(sent.at(-1)![0].content, /\[queued \d+m: cache expired, started cold on a summary\]/);
});

test("a queued cold continuation keeps its model and summary across a reload", async () => {
	fs.mkdirSync(path.dirname(forksFile), { recursive: true });
	fs.writeFileSync(forksFile, JSON.stringify({ maxLive: 1, maxReaders: 1 }));
	const gate = path.join(agentDir, "gate-queued-model");
	const { pi, tools, handlers, background, sent, appended, ctx } = harness(0);
	registryOf().restore([]);
	const old = await finishedFork(tools, ctx, 160_000, Date.now());
	await tools.fork.execute("c1", { task: `STUB_GATE:${gate}`, name: "holder" }, undefined, undefined, ctx);
	await tools.fork_resume.execute("c2", { name: "old", task: "STUB_INSPECT" }, undefined, undefined, ctx);
	assert.deepEqual(registryOf().get(old.id)?.queued, { message: registryOf().get(old.id)?.queued?.message, resume: false, mode: "cold", model: "prov/mod:high", summaryAt: 0 });
	await background.shutdown();
	sent.length = 0;
	registryOf().restore(registryOf().all().map((run) => (run.state === "lost" ? { ...run, state: "running" as const } : run)));
	registerFork(pi, [process.execPath, STUB], new Background(pi), async () => "SUMMARY");
	fs.writeFileSync(gate, "");
	await handlers.session_start({ reason: "reload" }, ctx);
	await handlers.before_agent_start({ messageType: "user", prompt: "go" }, ctx);
	for (let i = 0; registryOf().get(old.id)?.state === "running" && i < 500; i++) await new Promise((resolve) => setTimeout(resolve, 10));
	const unread = registryOf().get(old.id)?.unread ?? "";
	assert.ok(unread.includes('"--model","prov/mod:high"') && !unread.includes('"--session",'));
	const reply = appended.find(([type, entry]) => type === "result-cap" && String((entry as { text: string }).text).includes('"prov/mod:high"'));
	assert.match(JSON.parse(String((reply![1] as { text: string }).text).split("\n")[0].replace(/^echo: /, "")).prompt, /Do not redo them or reply with their results again:\nSUMMARY/);
});

test("the fork and fork_resume descriptions name the configured warm fork limit", () => {
	fs.mkdirSync(path.dirname(forksFile), { recursive: true });
	fs.writeFileSync(forksFile, JSON.stringify({ warmForkMaxTokens: 90_000 }));
	const { tools } = harness(0);
	assert.match(tools.fork.description, /over 90000 tokens of context/);
	assert.match(tools.fork_resume.description, /over 90000 tokens, or over 36000 once/);
});
