import assert from "node:assert/strict";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { test } from "node:test";

async function setup(mode = "tui") {
	const handlers: Record<string, ((...args: any[]) => void)[]> = {};
	const calls: any[] = [];
	const ui = { custom: async (_factory: unknown, options?: any) => void calls.push(options) };
	const extension = join(import.meta.dirname, "../../../src/llm_prompts/prompts/pi/extensions/ask-blocked/index.ts");
	(await import(pathToFileURL(extension).href)).default({ on: (name: string, handler: () => void) => (handlers[name] ??= []).push(handler) });
	const original = ui.custom;
	handlers.session_start.forEach((handler) => handler({}, { mode, ui }));
	const emit = (name: string, event: object) => handlers[name]?.forEach((handler) => handler(event, {}));
	return { ui, calls, emit, original };
}

test("ask_user dialog without blocked gets a question status", async () => {
	const { ui, calls, emit } = await setup();
	emit("tool_call", { toolName: "ask_user", input: { questions: [{ question: "Pick one?\nmore" }] } });
	await ui.custom(null, { overlay: true });
	assert.deepEqual(calls[0], { overlay: true, blocked: { kind: "question", message: "Pick one?" } });
});

test("single question input is used", async () => {
	const { ui, calls, emit } = await setup();
	emit("tool_call", { toolName: "ask_user", input: { question: "Why?" } });
	await ui.custom(null);
	assert.equal(calls[0].blocked.message, "Why?");
});

test("an existing blocked option is kept", async () => {
	const { ui, calls, emit } = await setup();
	emit("tool_call", { toolName: "ask_user", input: { question: "Why?" } });
	const blocked = { kind: "permission" };
	await ui.custom(null, { blocked });
	assert.equal(calls[0].blocked, blocked);
});

test("dialogs outside an ask_user call are untouched", async () => {
	const { ui, calls, emit } = await setup();
	await ui.custom(null, { overlay: true });
	emit("tool_call", { toolName: "ask_user", input: { question: "Why?" } });
	emit("tool_result", { toolName: "ask_user" });
	await ui.custom(null);
	assert.deepEqual(calls, [{ overlay: true }, undefined]);
});

test("nothing is patched without the terminal UI", async () => {
	const { ui, emit, original } = await setup("rpc");
	emit("tool_call", { toolName: "ask_user", input: { question: "Why?" } });
	assert.equal(ui.custom, original);
});
