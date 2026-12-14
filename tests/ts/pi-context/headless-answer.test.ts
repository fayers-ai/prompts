import assert from "node:assert/strict";
import { test } from "node:test";
import { dirname } from "node:path";
import { loadExtension, useEnv } from "../helpers.ts";

useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_HEADLESS: undefined });

test("a headless main session whose last message is only an emoji is asked once per prompt for its answer", async () => {
	const ext = await loadExtension("pi-context/index", { ctx: { hasUI: false } });
	const say = (text: string) => ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text }] } });
	const settle = (ctx = ext.ctx) => ext.fire("agent_before_settle", { outcome: "completed", entries: [], continue: false }, ctx);
	await say(" \u{1F98A}\uFE0F ");
	const asked = await settle();
	assert.equal(asked.continue, true);
	assert.match(asked.entries[0].content, /answer/);
	assert.equal(await settle(), undefined);
	await ext.fire("input", { text: "next" });
	assert.equal(await settle(ext.makeCtx({ hasUI: true })), undefined);
	await say("\u{1F98A} The PR merged.");
	assert.equal(await settle(), undefined);
});

test("a main session with a UI and PI_CONTEXT_HEADLESS=1 is asked for its answer", async () => {
	process.env.PI_CONTEXT_HEADLESS = "1";
	const ext = await loadExtension("pi-context/index", { ctx: { hasUI: true } });
	await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "\u{1F98A}" }] } });
	assert.equal((await ext.fire("agent_before_settle", { outcome: "completed", entries: [], continue: false })).continue, true);
});

test("a main session in print or JSON mode sets PI_CONTEXT_HEADLESS=1 for the hooks it runs", async () => {
	const start = async (hasUI: boolean) => {
		const ext = await loadExtension("pi-context/index", { ctx: { hasUI } });
		ext.ctx.sessionManager = { ...ext.ctx.sessionManager, getEntries: () => [], getBranch: () => [] };
		await ext.fire("session_start", { reason: "startup" });
	};
	await start(true);
	assert.equal(process.env.PI_CONTEXT_HEADLESS, undefined);
	await start(false);
	assert.equal(process.env.PI_CONTEXT_HEADLESS, "1");
});

test("loading the extension keeps the worktrees it prunes inside the test's temp root", async () => {
	await loadExtension("pi-context/index", { ctx: { hasUI: false } });
	const { worktreesRoot } = await import("../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/session.ts");
	assert.ok(worktreesRoot().startsWith(dirname(process.env.TMPDIR!)));
});
