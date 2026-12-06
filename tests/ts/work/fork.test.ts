import assert from "node:assert/strict";
import { test } from "node:test";
import { tempDir, useEnv } from "../helpers.ts";
import { addAsks } from "./asks.ts";
import { Background } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { registryOf } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const agentDir = tempDir("fork-work");
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined });

test("fork and fork_resume with a work key that names no ask fail and list the open asks, before starting anything", async () => {
	const tools: Record<string, any> = {};
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), getActiveTools: () => [], getAllTools: () => [] } as any;
	registerFork(pi, [process.execPath], new Background(pi));
	const cwd = addAsks(agentDir, tempDir("fork-work-repo"), ["real-ask"]);
	const ctx = { cwd, model: { provider: "prov", id: "mod" }, sessionManager: { getSessionId: () => "main-id" } };
	const unknown = /unknown ask "just-slow"\. Open asks: real-ask/;
	await assert.rejects(tools.fork.execute("c", { task: "t", work: "just-slow" }, undefined, undefined, ctx), unknown);
	await assert.rejects(tools.fork_resume.execute("c", { name: "x", task: "t", work: "just-slow" }, undefined, undefined, ctx), unknown);
	assert.deepEqual(registryOf().all(), []);
});
