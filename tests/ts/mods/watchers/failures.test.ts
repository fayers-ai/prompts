import assert from "node:assert/strict";
import { test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

/** A fake mods API whose installed watcher settings are `config`. */
function fakeSession(config: object) {
	const noop = async () => {};
	return {
		tool: { register: noop },
		command: { register: noop },
		fs: { read: async () => JSON.stringify(config) },
		env: { get: async () => undefined },
		process: { run: async () => ({ exitCode: 0, stdout: "[]" }) },
		session: { root: async () => "/repo", usage: async () => ({ context: { percent: 10 } }), messages: async () => [] },
		ui: { invalidate: () => {}, toast: () => {} },
		clock: { now: async () => 0, after: () => ({ cancel: () => {} }) },
	};
}

/** Starts a session, fails a Read and a Bash call, and returns the context of the next prompt. */
async function contextAfterFailures(config: object, between: { tool_name: string; tool_input: object }[] = []) {
	const mod = await loadMod("index.js");
	const $ = fakeSession(config);
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("classic.PostToolUseFailure", $, { tool_name: "Read", tool_input: { file_path: "/repo/missing.md" }, error: "File does not exist." }));
	await Promise.all(mod.fire("classic.PostToolUseFailure", $, { tool_name: "Bash", tool_input: { command: "just test" }, error: "Command exited with code 2" }));
	for (const call of between) await Promise.all(mod.fire("classic.PostToolUse", $, call));
	const [submitted] = await Promise.all(mod.fire("prompt.submit", $, { text: "next" }));
	return (submitted.context ?? []).join("\n");
}

test("in maintenance mode only, a failed tool call reaches the next prompt as a failure note", async () => {
	const context = await contextAfterFailures({ maintenance: true });
	assert.match(context, /- NEW Read: File does not exist\. \(x1\), not acted on/);
	assert.match(context, /- NEW bash\[just\] exit 2 \(x1\), not acted on/);
	assert.match(context, /MUST start an agent to investigate/);
	assert.doesNotMatch(await contextAfterFailures({}), /failed tool calls/);
});

test.each([
	["a native subagent started", { tool_name: "Agent", tool_input: { description: "investigate", prompt: "Investigate the failure class Read: File does not exist." } }],
	["a message steering a teammate", { tool_name: "SendMessage", tool_input: { to: "investigator", message: "Also cover the failure class Read: File does not exist." } }],
])("%s for a failure class marks it covered", async (_name, call) => {
	const context = await contextAfterFailures({ maintenance: true }, [call]);
	assert.doesNotMatch(context, /Read: File does not exist\..*not acted on/);
	assert.match(context, /bash\[just\] exit 2 \(x1\), not acted on/);
});
