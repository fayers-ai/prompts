import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { tempDir, useEnv } from "../../helpers.ts";
import { Background } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

const [agentDir, workspace] = ["agent", "workspace"].map((name) => fs.realpathSync(tempDir(`fork-checkout-${name}`)));
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined });

test("refuses a writer in a directory that is not a git checkout but holds one, naming the checkout to pass as target", async () => {
	const pkg = path.join(workspace, "src", "Pkg");
	fs.mkdirSync(pkg, { recursive: true });
	execFileSync("git", ["init", "-q", pkg]);
	const tools: Record<string, any> = {};
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), appendEntry: () => {}, sendMessage: () => {}, getThinkingLevel: () => "high", getSettings: () => ({}), getActiveTools: () => ["read"], getAllTools: () => [] } as any;
	registerFork(pi, [process.execPath, path.join(import.meta.dirname, "../../fixtures/fork-stub.mjs")], new Background(pi), async () => "SUMMARY");
	const ctx = { cwd: workspace, isIdle: () => true, tools: [], getSystemPrompt: () => "", model: { provider: "prov", id: "mod" }, modelRegistry: { find: () => ({ contextWindow: 200_000 }), getAvailable: () => [] }, getContextUsage: () => ({ tokens: 1000, contextWindow: 200_000, percent: 0 }), sessionManager: { getBranch: () => [], getHeader: () => ({ type: "session", version: 3, id: "main-id", timestamp: "t", cwd: workspace }), getSessionId: () => "main-id" } };
	await assert.rejects(tools.fork.execute("call-id", { task: "STUB_INSPECT", role: "writer", name: "nested" }, undefined, undefined, ctx), new RegExp(`^Error: ${workspace} is not a git checkout but holds the checkout ${pkg}: pass it as target, so the writer gets its own worktree$`));
});
