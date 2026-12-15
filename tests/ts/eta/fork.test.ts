import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterAll, test } from "vitest";
import { tempDir, useEnv } from "../helpers.ts";
import { addAsks } from "../work/asks.ts";
import { registryOf } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { Background } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { modelKey } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/measure/measured.ts";

const STUB = path.join(import.meta.dirname, "fixtures/fork-stub.mjs");
const agentDir = fs.realpathSync(tempDir("pi-context-eta-fork"));
afterAll(() => fs.rmSync(agentDir, { recursive: true }));
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined, PI_CACHE_RETENTION: undefined });

test("a fork takes the type of the ask it staffs as its key at start, and a fork with no ask takes its role", async () => {
	const tools: Record<string, any> = {};
	const pi = { on: () => undefined, registerTool: (tool: any) => (tools[tool.name] = tool), appendEntry: () => undefined, sendMessage: () => undefined, getThinkingLevel: () => "high", getSettings: () => ({}), getActiveTools: () => ["read"], getAllTools: () => [{ name: "read", description: "r", parameters: {}, exposure: "direct" }] } as any;
	registerFork(pi, [process.execPath, STUB], new Background(pi), async () => "SUMMARY");
	const cwd = addAsks(agentDir, tempDir("pi-context-eta-fork-repo"), ["bug"], "main-id", "fix");
	const branch = [{ type: "message", id: "u1", message: { role: "user", content: "u1" } }];
	const ctx = { cwd, isIdle: () => true, tools: [], getSystemPrompt: () => "", executeTool: async () => ({ result: { content: [], details: {} }, isError: false }), model: { provider: "prov", id: "mod", cost: { input: 3, cacheRead: 0.3, cacheWrite: 3.75 } }, modelRegistry: { find: () => ({ contextWindow: 200_000, cost: { input: 3, cacheRead: 0.3, cacheWrite: 3.75 } }) }, getContextUsage: () => ({ tokens: 1000, contextWindow: 200_000, percent: 0 }), sessionManager: { getBranch: () => branch, getHeader: () => ({ type: "session", version: 3, id: "main-id", timestamp: "t", cwd }), getSessionId: () => "main-id", getEntries: () => [] } };
	registryOf().restore([]);
	await tools.fork.execute("c1", { task: "STUB_REPORT", name: "staffer", work: "bug" }, undefined, undefined, ctx);
	await tools.fork.execute("c2", { task: "STUB_REPORT", name: "plain" }, undefined, undefined, ctx);
	const etaOf = (name: string) => registryOf().all().find((run) => run.name === name)?.eta;
	assert.deepEqual(etaOf("staffer")?.key, { type: "fix", typeSource: "work", role: "reader", agent: null, model: modelKey(ctx as any) });
	assert.deepEqual(etaOf("plain")?.key, { type: "reader", typeSource: "role", role: "reader", agent: null, model: modelKey(ctx as any) });
});
