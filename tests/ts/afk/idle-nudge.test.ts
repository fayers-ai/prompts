import assert from "node:assert/strict";
import { test } from "node:test";
import { Background, registerBackgroundHooks } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { Registry, type Run } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const run = (id: string): Run => ({ id, name: id, role: "reader", state: "running", task: "t", startedAt: 1 });

test("while AFK is on with no fork live and a writer slot free, main's settle carries one nudge to staff open work until a fork runs or the user writes", async () => {
	const handlers: Record<string, (event: any, ctx: any) => any> = {};
	const pi = { on: (event: string, handler: any) => (handlers[event] = handler), sendMessage: () => {}, appendEntry: () => {} };
	const registry = new Registry();
	const background = new Background(pi as any, registry);
	registerBackgroundHooks(pi as any, background, registry);
	let afk = true;
	background.capacity = { limit: () => 2, afk: () => afk };
	const settle = () => handlers.agent_before_settle({ entries: [], continue: false }, { isIdle: () => true, hasUI: true });
	const userWrites = () => handlers.before_agent_start({ messageType: "user", prompt: "hi" }, {});
	registry.start(run("a"));
	assert.equal(await settle(), undefined);
	background.cancel("a");
	const nudge = { entries: [{ type: "custom_message", customType: "pi-context-results", content: "0 forks running while AFK. [slots: 2 writer, 2 reader free: with a writer slot free, staff open work per the afk skill]", display: true }], continue: true };
	assert.deepEqual(await settle(), nudge);
	assert.equal(await settle(), undefined);
	userWrites();
	assert.deepEqual(await settle(), nudge);
	registry.start(run("b"));
	assert.equal(await settle(), undefined);
	background.cancel("b");
	assert.deepEqual(await settle(), nudge);
	registry.start(run("c"));
	background.track("c");
	background.finish({ isIdle: () => true } as any, "c", { state: "done", outcome: "done", ref: "rc" }, "OUTCOME done ref:rc");
	handlers.agent_settled({ aborted: false }, {});
	assert.deepEqual(await settle(), nudge);
	userWrites();
	afk = false;
	assert.equal(await settle(), undefined);
});
