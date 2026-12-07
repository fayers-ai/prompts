import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { tempDir, useEnv } from "../../helpers.ts";
import { Background } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { isLive, registryOf } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const [agentDir, repo] = ["agent", "repo"].map((name) => fs.realpathSync(tempDir(`resume-packages-${name}`)));
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined, PI_CONTEXT_TEST_CMD: "true" });
const eventually = async (done: () => boolean) => { for (let i = 0; !done() && i < 500; i++) await new Promise((resolve) => setTimeout(resolve, 10)); };

test("a resumed writer whose worktree has a lockfile but no node_modules is told to install its packages", async () => {
	for (const args of ["init -q -b main", "config user.email t@example.com", "config user.name t", "commit -q --allow-empty -m start"]) execFileSync("git", args.split(" "), { cwd: repo });
	const [tools, appended]: [Record<string, any>, unknown[][]] = [{}, []];
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), appendEntry: (...args: unknown[]) => appended.push(args), sendMessage: () => {}, getThinkingLevel: () => "high", getSettings: () => ({}), getActiveTools: () => ["read"], getAllTools: () => [] } as any;
	registerFork(pi, [process.execPath, path.join(import.meta.dirname, "../../fixtures/fork-stub.mjs")], new Background(pi), async () => "SUMMARY");
	const ctx = { cwd: repo, isIdle: () => true, tools: [], getSystemPrompt: () => "", model: { provider: "prov", id: "mod" }, modelRegistry: { find: () => ({ contextWindow: 200_000 }), getAvailable: () => [] }, getContextUsage: () => ({ tokens: 1000, contextWindow: 200_000, percent: 0 }), sessionManager: { getBranch: () => [], getHeader: () => ({ type: "session", version: 3, id: "main-id", timestamp: "t", cwd: repo }), getSessionId: () => "main-id" } };
	const [life, run] = [path.join(agentDir, "life.log"), () => registryOf().all().find((candidate) => candidate.name === "packages")!];
	await tools.fork.execute("call-id", { task: `STUB_STEER STUB_LIFE:${life}`, role: "writer", name: "packages" }, undefined, undefined, ctx);
	await eventually(() => fs.existsSync(life));
	await tools.fork_cancel.execute("c", { name: "packages" }, undefined, undefined, ctx);
	fs.writeFileSync(path.join(run().worktree!, "pnpm-lock.yaml"), "lockfileVersion: '9.0'\n");
	await tools.fork_resume.execute("r", { name: "packages", task: "go on" }, undefined, undefined, ctx);
	await eventually(() => appended.some(([, entry]) => /go on/.test((entry as { text?: string }).text ?? "")));
	assert.match((appended.at(-1)![1] as { text: string }).text, /node_modules is not installed: run `pnpm install --frozen-lockfile` before you run tests\./);
	await eventually(() => !isLive(run()));
});
