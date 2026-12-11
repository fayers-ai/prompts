import assert from "node:assert/strict";
import { test } from "node:test";
import { tempDir, useEnv } from "../../helpers.ts";
import { addAsks } from "../asks.ts";
import { Background } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { registryOf } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const agentDir = tempDir("fork-ask-key");
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined });

const setup = (keys: string[]) => {
	const tools: Record<string, any> = {};
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), getActiveTools: () => [], getAllTools: () => [] } as any;
	registerFork(pi, [process.execPath], new Background(pi));
	const cwd = addAsks(agentDir, tempDir("fork-ask-key-repo"), keys);
	const ctx = { cwd, model: { provider: "prov", id: "mod" }, sessionManager: { getSessionId: () => "main-id", getBranch: () => [] } };
	return { tools, ctx };
};
const start = (id: string, name: string, work: string) => registryOf().start({ id, name, role: "writer", state: "running", task: "t", work, files: tempDir(`fork-ask-key-${id}`), startedAt: 1 });

test("fork_resume with a task given a work ask key that one fork staffs acts on that fork and says so", async () => {
	const { tools, ctx } = setup(["ask-one"]);
	start("one1", "one-fork", "ask-one");
	const result = await tools.fork_resume.execute("r", { name: "ask-one", task: "next" }, undefined, undefined, ctx);
	assert.match(result.content[0].text, /^fork one-fork staffs ask ask-one: queued for fork one-fork/);
	assert.equal(registryOf().get("one1")?.next, "next");
});

test("fork_cancel given a work ask key that one fork staffs drops that fork's queued task and says so", async () => {
	const { tools, ctx } = setup(["ask-cancel"]);
	start("c1", "cancel-fork", "ask-cancel");
	registryOf().update("c1", { next: "later" });
	const result = await tools.fork_cancel.execute("c", { name: "ask-cancel" }, undefined, undefined, ctx);
	assert.match(result.content[0].text, /^fork cancel-fork staffs ask ask-cancel: dropped the queued task of fork cancel-fork: later/);
});

test("fork_resume given a work ask key that two forks staff keeps the error", async () => {
	const { tools, ctx } = setup(["ask-two"]);
	start("t1", "two-a", "ask-two");
	start("t2", "two-b", "ask-two");
	await assert.rejects(tools.fork_resume.execute("r", { name: "ask-two" }, undefined, undefined, ctx), /no lost fork ask-two to resume.*ask-two is a work ask key, not a fork/);
});
