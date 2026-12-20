import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, test } from "vitest";
import { loadExtension, useEnv } from "../helpers.ts";

const dir = mkdtempSync(join(tmpdir(), "cd-prefix-"));
mkdirSync(join(dir, "rules"));
writeFileSync(join(dir, "conditional-rules.json"), JSON.stringify({ "cwd:/new": ["maint.md"] }));
writeFileSync(join(dir, "rules", "maint.md"), "MAINT RULE");
useEnv(() => ({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_HEADLESS: undefined }));
afterAll(() => rmSync(dir, { recursive: true }));

const OLD = "/old";
const NEW = "/new";
const saved = { cwd: OLD, systemPrompt: "OLD PROMPT with OLD AGENTS and GLOBAL", tools: ["read", "bash"] };
const entry = (customType: string, data: unknown) => ({ type: "custom", customType, data });

async function turn(cwd: string, branch: object[], systemPrompt = "NEW PROMPT", active = ["read", "extra"]) {
	const ext = await loadExtension("load-when", { agentDir: dir, pi: { allTools: [{ name: "read" }, { name: "bash" }, { name: "extra" }] } });
	ext.pi.activeTools = active;
	const ctx = ext.makeCtx({ cwd, sessionManager: { getBranch: () => branch } as any });
	const contextFiles = [
		{ path: join(dir, "AGENTS.md"), content: "GLOBAL" },
		{ path: "/old/AGENTS.md", content: "OLD AGENTS" },
		{ path: "/new/AGENTS.md", content: "NEW AGENTS" },
	];
	const result = await ext.fire("before_agent_start", { systemPrompt, systemPromptOptions: { cwd, contextFiles } }, ctx);
	return { result, pi: ext.pi };
}

test("the first turn saves the prompt and tools and changes nothing", async () => {
	const { result, pi } = await turn(OLD, []);
	assert.equal(result, undefined);
	assert.deepEqual(pi.appended, [["cd-prefix", { cwd: OLD, systemPrompt: "NEW PROMPT", tools: ["read", "extra"] }]]);
});

test("a later turn in the same directory saves nothing new while the prompt is unchanged", async () => {
	const branch = [entry("cd-prefix", { cwd: OLD, systemPrompt: "NEW PROMPT", tools: ["read", "extra"] })];
	const { result, pi } = await turn(OLD, branch);
	assert.equal(result, undefined);
	assert.deepEqual(pi.appended, []);
});

test("after a directory switch the saved tools return and the new directory goes in one message", async () => {
	const { result, pi } = await turn(NEW, [entry("cd-prefix", saved)], "NEW PROMPT", ["bash", "read"]);
	assert.equal(result.systemPrompt, undefined);
	assert.deepEqual(pi.activeTools, ["read", "bash"]);
	assert.equal(result.message.customType, "cd-context");
	assert.match(result.message.content, /working directory is now \/new/);
	assert.match(result.message.content, /NEW AGENTS/);
	assert.match(result.message.content, /MAINT RULE/);
	assert.doesNotMatch(result.message.content, /## \/old\/AGENTS\.md/);
	assert.equal(result.message.display, false);
});

test("a tool only the new directory enables follows the saved tools", async () => {
	const { pi } = await turn(NEW, [entry("cd-prefix", saved)], "NEW PROMPT", ["extra", "bash", "read"]);
	assert.deepEqual(pi.activeTools, ["read", "bash", "extra"]);
});

test("a tool the new directory has turned off stays off", async () => {
	const { pi } = await turn(NEW, [entry("cd-prefix", saved)], "NEW PROMPT", ["read", "extra"]);
	assert.deepEqual(pi.activeTools, ["read", "extra"]);
});

const told = (cwd: string) => ({ type: "custom_message", customType: "cd-context", details: { cwd } });

test("the switch message goes once per switch", async () => {
	const { result } = await turn(NEW, [entry("cd-prefix", saved), told(NEW)]);
	assert.equal(result, undefined);
});

test("a return to an earlier directory goes in a message again", async () => {
	const { result } = await turn(NEW, [entry("cd-prefix", saved), told(NEW), told("/other")]);
	assert.match(result.message.content, /working directory is now \/new/);
	const back = await turn(OLD, [entry("cd-prefix", saved), told(NEW)]);
	assert.match(back.result.message.content, /working directory is now \/old/);
});
