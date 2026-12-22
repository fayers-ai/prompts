import assert from "node:assert/strict";
import { test, vi } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

const settle = () => new Promise((resolve) => setImmediate(resolve));

const REPLY = '```json\n{"new_work": [{"quote": "track it", "confidence": 0.9}]}\n```';

/** A fake mods API whose installed watcher settings are `config` and whose reply wording checks are `lint`, with the session `messages`. */
function fakeSession(config: object, messages: object[] = [], lint: object = {}) {
	const modelCalls: { model: string; prompt: string; system: string }[] = [];
	const tools: { name: string; description: string; inputSchema: { properties: Record<string, unknown> } }[] = [];
	const noop = async () => {};
	const complete = async (request: { model: string; prompt: string; system: string }) => {
		modelCalls.push(request);
		return { isAnswered: true, text: REPLY };
	};
	const $ = {
		tool: { register: async (tool: (typeof tools)[number]) => tools.push(tool), call: async () => ({}) },
		command: { register: noop },
		fs: { read: async (file: string) => (file.endsWith("prompt-lint.json") ? JSON.stringify(lint) : JSON.stringify(config)), write: noop, exists: async () => false },
		env: { get: async () => undefined },
		process: { run: async () => ({ exitCode: 0, stdout: "[]" }), hookEnv: () => ({ CLAUDE_PID: "1" }) },
		session: { root: async () => "/repo", id: () => "s1", usage: async () => ({ context: { percent: 10 } }), messages: async () => messages, append: noop },
		model: { complete },
		ui: { invalidate: () => {}, toast: () => {} },
		clock: { now: async () => 0, after: () => ({ cancel: () => {} }) },
	};
	return { $, modelCalls, tools };
}

/** Starts a maintenance-mode session, fails each of `failures`, and returns the context of the next prompt. */
async function contextAfter(failures: { tool_name: string; tool_input: object; error: string }[]) {
	const mod = await loadMod("index.js");
	const { $ } = fakeSession({ maintenance: true });
	await Promise.all(mod.fire("session.start", $, {}));
	for (const failure of failures) await Promise.all(mod.fire("classic.PostToolUseFailure", $, failure));
	const [submitted] = await Promise.all(mod.fire("prompt.submit", $, { text: "next" }));
	return (submitted.context ?? []).join("\n");
}

const readFailure = { tool_name: "Read", tool_input: { file_path: "/repo/missing.md" }, error: "File does not exist." };

test("the failure note for a new failure class names no fork_steer tool", async () => {
	const context = await contextAfter([readFailure]);
	assert.match(context, /MUST start an agent to investigate each NEW class/);
	assert.doesNotMatch(context, /fork_steer/);
});

test("a grep that fails with Exit code 1 and no other output is not counted as a failure, and Exit code 2 of another command is", async () => {
	const context = await contextAfter([
		readFailure,
		{ tool_name: "Bash", tool_input: { command: "grep needle file.txt" }, error: "Exit code 1" },
		{ tool_name: "Bash", tool_input: { command: "just test" }, error: "Exit code 2" },
	]);
	assert.match(context, /- NEW bash\[just\] exit 2 \(x1\), not acted on/);
	assert.doesNotMatch(context, /bash\[grep\]/);
});

/** How many model calls the work watcher makes for a main turn whose assistant called `mcp__fai__work` with `action`. */
async function workWatcherCalls(action: string) {
	const mod = await loadMod("index.js");
	const messages = [
		{ role: "user", text: "track it", toolUses: [] },
		{ role: "assistant", text: "ok", toolUses: [{ tool: "mcp__fai__work", input: { action }, text: "done" }] },
	];
	const { $, modelCalls } = fakeSession({ workWatcher: true, workWatcherModel: "haiku" }, messages);
	vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => ({}) }));
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	vi.unstubAllGlobals();
	return modelCalls.length;
}

test("a main turn that added work through mcp__fai__work is not sent to the work watcher, and one that only listed work is", async () => {
	assert.equal(await workWatcherCalls("add"), 0);
	assert.equal(await workWatcherCalls("list"), 1);
});

test("a watcher that is quiet while AFK is skipped once the AFK skill has marked the session AFK", async () => {
	const mod = await loadMod("index.js");
	const { $ } = fakeSession({ agreeabilityWatcher: true, agreeabilityWatcherModel: "haiku" });
	await Promise.all(mod.fire("session.start", $, {}));
	const shown = async () => (await Promise.all(mod.fire("command.run", $, { command: "watcher" })))[0].text;
	assert.match(await shown(), /Agreeability watcher: haiku/);
	await Promise.all(mod.fire("prompt.submit", $, { text: "/afk", command: { name: "afk", args: "" } }));
	assert.match(await shown(), /Agreeability watcher: off/);
});

/** The prompt context after a main turn that answered `answer`, with `listed` saying whether it called fork_list first. */
async function noteAfterAnswer(answer: string, listed: boolean) {
	const mod = await loadMod("index.js");
	const { $ } = fakeSession({}, [], { "fork-claim": { pattern: String.raw`\bwarm\b`, flags: "i" } });
	await Promise.all(mod.fire("session.start", $, {}));
	if (listed) await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__fork_list" }));
	await Promise.all(mod.fire("turn.complete", $, { answer, reason: "answer" }));
	const [submitted] = await Promise.all(mod.fire("prompt.submit", $, { text: "next" }));
	return (submitted.context ?? []).join("\n");
}

test("a fork state claim in a main answer gets the fork-claim note unless the turn called mcp__fai__fork_list", async () => {
	assert.match(await noteAfterAnswer("The fork is warm.", false), /fork-claim/);
	assert.doesNotMatch(await noteAfterAnswer("The fork is warm.", true), /fork-claim/);
});
