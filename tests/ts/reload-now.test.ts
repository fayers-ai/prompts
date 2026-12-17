import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { loadExtension, useEnv } from "./helpers.ts";

const RELOAD = ["/reload-now", { expandPromptTemplates: true }];

const CONTINUE = "Reload finished. Continue the task. If nothing is open, end the turn with no reply text.";

useEnv({ PI_CONTEXT_CHILD: "" });

type Loaded = Awaited<ReturnType<typeof loadExtension>>;

async function runCommand(ext: Loaded, idle: boolean, loadNew = true, busyAfter = false) {
	const copies: Loaded[] = [];
	let reloads = 0;
	const reload = async () => {
		reloads++;
		if (!loadNew) return;
		const copy = await loadExtension("llm-prompts/reload-now");
		copies.push(copy);
		const send = copy.pi.sendUserMessage;
		if (busyAfter) copy.pi.sendUserMessage = async (...args: Parameters<typeof send>) => (args[1]?.deliverAs ? send(...args) : Promise.reject(new Error("Agent is already processing.")));
		await copy.fire("session_start", { reason: "reload" }, copy.ctx);
	};
	await ext.runCommand("reload-now", "", ext.makeCtx({ isIdle: () => idle, reload }));
	return { copies, reloads };
}

describe("reload_now", () => {
	test("reloads after the turn settles, once", async () => {
		const ext = await loadExtension("llm-prompts/reload-now");
		const result = await ext.callTool("reload_now");
		assert.equal(result.terminate, true);
		assert.deepEqual(ext.pi.sent, []);
		await ext.fire("agent_settled", { aborted: false });
		await ext.fire("agent_settled", { aborted: false });
		assert.deepEqual(ext.pi.sent, [RELOAD]);
	});

	test("a delegate can neither call it nor run the command", async () => {
		process.env.PI_CONTEXT_CHILD = "/tmp/handshake.json";
		const ext = await loadExtension("llm-prompts/reload-now");
		await assert.rejects(ext.callTool("reload_now"), /delegate/);
		await ext.fire("agent_settled", { aborted: false });
		assert.deepEqual(ext.pi.sent, []);
		const { reloads } = await runCommand(ext, true);
		assert.equal(reloads, 0);
	});

	test("it warns of the forks' cache cost once, then reloads on a repeat call", async () => {
		const key = Symbol.for("pi-context.registry");
		(globalThis as any)[key] = { live: () => [{ name: "a", context: 120_000 }, { name: "b" }] };
		try {
			const ext = await loadExtension("llm-prompts/reload-now");
			await assert.rejects(ext.callTool("reload_now"), /background forks a, b are still running.*~120K tokens.*Call reload_now again/s);
			await ext.fire("agent_settled", { aborted: false });
			assert.deepEqual(ext.pi.sent, []);
			assert.equal((await ext.callTool("reload_now")).terminate, true);
			await ext.fire("agent_settled", { aborted: false });
			assert.deepEqual(ext.pi.sent, [RELOAD]);
		} finally {
			delete (globalThis as any)[key];
		}
	});

	test("the command reloads, then the new copy continues the task", async () => {
		const ext = await loadExtension("llm-prompts/reload-now");
		const { copies: [copy] } = await runCommand(ext, true);
		assert.deepEqual(copy.pi.sent, []);
		assert.deepEqual(copy.pi.sentMessages, [[{ customType: "session-continue", content: CONTINUE, display: false }, { deliverAs: "followUp", triggerTurn: true }]]);
		assert.deepEqual(ext.pi.sent, []);
	});

	test("the new copy continues the task when a run already started after the reload", async () => {
		const ext = await loadExtension("llm-prompts/reload-now");
		const { copies: [copy] } = await runCommand(ext, true, true, true);
		assert.deepEqual(copy.pi.sent, []);
		assert.deepEqual(copy.pi.sentMessages, [[{ customType: "session-continue", content: CONTINUE, display: false }, { deliverAs: "followUp", triggerTurn: true }]]);
	});
});
