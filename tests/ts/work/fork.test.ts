import assert from "node:assert/strict";
import { test } from "vitest";
import { tempDir, useEnv } from "../helpers.ts";
import { addAsks } from "./asks.ts";
import { load } from "./helpers.ts";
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
	const unknown = /unknown ask "just-slow"\. Open asks: real-ask\. Run work add with key "just-slow" first, then fork again\. If work add was refused, fix its reason \(an ask with no tracker item.*sweep.*adds with type research or chore, and a small fix with type fix\)\./;
	await assert.rejects(tools.fork.execute("c", { task: "t", work: "just-slow" }, undefined, undefined, ctx), unknown);
	await assert.rejects(tools.fork_resume.execute("c", { name: "x", task: "t", work: "just-slow" }, undefined, undefined, ctx), unknown);
	assert.deepEqual(registryOf().all(), []);
});

test("fork_resume and fork_steer given a work ask key name the newest fork when several staff it", async () => {
	const tools: Record<string, any> = {};
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), getActiveTools: () => [], getAllTools: () => [] } as any;
	registerFork(pi, [process.execPath], new Background(pi));
	const cwd = addAsks(agentDir, tempDir("fork-work-key-repo"), ["staffed-ask"]);
	const ctx = { cwd, model: { provider: "prov", id: "mod" }, sessionManager: { getSessionId: () => "main-id" } };
	registryOf().start({ id: "staff1", name: "staffer", role: "writer", state: "done", task: "t", work: "staffed-ask", files: tempDir("fork-work-key-files"), startedAt: 1 });
	registryOf().start({ id: "staff2", name: "staffer2", role: "writer", state: "done", task: "t", work: "staffed-ask", files: tempDir("fork-work-key-files2"), startedAt: 2 });
	const hint = /staffed-ask is a work ask key, not a fork\. Fork staffer2 staffs it\./;
	await assert.rejects(tools.fork_steer.execute("s", { name: "staffed-ask", message: "m" }, undefined, undefined, ctx), hint);
	await assert.rejects(tools.fork_resume.execute("r", { name: "staffed-ask" }, undefined, undefined, ctx), hint);
	await assert.rejects(tools.fork_resume.execute("r", { name: "staffed-ask", task: "t" }, undefined, undefined, ctx), hint);
});

test("fork_steer with a work key attaches a running fork with no work key to that ask", async () => {
	const tools: Record<string, any> = {};
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), getActiveTools: () => [], getAllTools: () => [] } as any;
	const background = new Background(pi);
	background.steer = async () => undefined;
	registerFork(pi, [process.execPath], background);
	const cwd = addAsks(agentDir, tempDir("fork-work-attach-repo"), ["attach-ask"]);
	const ctx = { cwd, model: { provider: "prov", id: "mod" }, sessionManager: { getSessionId: () => "main-id", getBranch: () => [] } };
	registryOf().start({ id: "loose1", name: "loose", role: "writer", state: "running", task: "t", startedAt: 1 });
	await assert.rejects(tools.fork_steer.execute("s", { name: "loose", message: "m", work: "nope" }, undefined, undefined, ctx), /unknown ask "nope"/);
	await tools.fork_steer.execute("s", { name: "loose", message: "m", work: "attach-ask" }, undefined, undefined, ctx);
	assert.equal(registryOf().get("loose1")?.work, "attach-ask");
});

test("work given a fork name as the key names the ask that fork works", async () => {
	const { work } = await load();
	await work({ action: "add", key: "real-ask", text: "fix it" });
	registryOf().start({ id: "named1", name: "scribe", role: "writer", state: "running", task: "t", work: "real-ask", startedAt: 1 });
	await assert.rejects(work({ action: "wait", key: "scribe", on: "pr" }), /unknown ask "scribe"\. scribe is a fork name, not an ask key\. Fork scribe works ask real-ask\./);
});

test("work on a key dropped earlier names the drop and how to track it again, and a never-seen key stays bare", async () => {
	const { work } = await load();
	await work({ action: "add", key: "gone-ask", text: "fix it" });
	await work({ action: "drop", key: "gone-ask" });
	for (const action of ["link", "wait", "done", "start"] as const) await assert.rejects(work({ action, key: "gone-ask", ref: "#1", on: "pr" }), /^Error: unknown ask "gone-ask"\. gone-ask was dropped earlier this session\. Run `work add gone-ask <text> ref:<ref>` to track it again$/);
	await assert.rejects(work({ action: "link", key: "never-ask", ref: "#1" }), /^Error: unknown ask "never-ask"$/);
});
