import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension, useEnv } from "./helpers.ts";

const usage = (cacheRead: number, cacheWrite: number) => ({ input: 10, cacheRead, cacheWrite, cost: { input: 0, cacheRead: cacheRead * 0.3e-6, cacheWrite: cacheWrite * 3.75e-6 } });
const assistant = (cacheRead: number, cacheWrite: number, timestamp: number) => ({ role: "assistant", usage: usage(cacheRead, cacheWrite), timestamp });
const result = { toolCallId: "c", toolName: "bash", input: {}, content: [{ type: "text", text: "out" }], isError: false };

describe("cache miss notice", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_FORK_MODE: undefined, PI_CACHE_RETENTION: undefined });

	test("reports a resumed fork's first request miss, and skips a new fork's first request", async () => {
		const branch: unknown[] = [{ type: "message", message: assistant(100_000, 40_000, 0) }, { type: "thinking_level_change", thinkingLevel: "high" }];
		process.env.PI_CONTEXT_CHILD = "handshake.json";
		for (const [mode, reported] of [["resume", true], ["warm", false]] as const) {
			process.env.PI_CONTEXT_FORK_MODE = mode;
			const ext = await loadExtension("cache-miss-notice");
			ext.ctx.sessionManager.getBranch = () => branch as never;
			await ext.fire("message_end", { message: assistant(1_000, 140_000, 60_000) });
			assert.equal(Boolean(await ext.fire("tool_result", result)), reported, mode);
		}
	});

	test("tells the model once, on the next tool result, about a miss after a thinking level change", async () => {
		const branch: unknown[] = [{ type: "message", message: assistant(100_000, 40_000, 0) }, { type: "thinking_level_change", thinkingLevel: "high" }];
		const ext = await loadExtension("cache-miss-notice");
		ext.ctx.sessionManager.getBranch = () => branch as never;
		await ext.fire("message_end", { message: assistant(1_000, 140_000, 60_000) });

		const out = await ext.fire("tool_result", result);
		assert.equal(out.content[0].text, "out");
		assert.equal(out.content[1].text, "[cache] miss: 139k re-written (~$0.48) after a thinking level change to high. If an extension or your own action caused it, fix that.");
		assert.equal(await ext.fire("tool_result", result), undefined);
	});

	for (const [shape, rewind] of [
		["message", [{ type: "context_edit", targetId: "a", replacement: null }, { type: "custom_message", customType: "checkpoint-fold", content: "[checkpoint summary to \"m\"] ..." }]],
		["result", [{ type: "context_edit", targetId: "a", replacement: null }, { type: "context_edit", targetId: "r", replacement: { content: [{ type: "text", text: "[checkpoint summary to \"m\"] ..." }] } }]],
	] as const) {
		test(`names a checkpoint rewind in the ${shape} shape as the cause of a miss`, async () => {
			const branch: unknown[] = [{ type: "message", message: assistant(100_000, 40_000, 0) }, ...rewind];
			const ext = await loadExtension("cache-miss-notice");
			ext.ctx.sessionManager.getBranch = () => branch as never;
			await ext.fire("message_end", { message: assistant(1_000, 140_000, 60_000) });
			assert.match((await ext.fire("tool_result", result)).content[1].text, / after a checkpoint rewind\. /);
		});
	}

	test("tells the model at the next run start about a miss on a turn with no tool call", async () => {
		const branch: unknown[] = [{ type: "message", message: assistant(100_000, 40_000, 0) }, { type: "thinking_level_change", thinkingLevel: "high" }];
		const ext = await loadExtension("cache-miss-notice");
		ext.ctx.sessionManager.getBranch = () => branch as never;
		await ext.fire("message_end", { message: assistant(1_000, 140_000, 60_000) });
		await ext.fire("turn_end", {});
		const out = await ext.fire("before_agent_start", { messageType: "user", prompt: "next" });
		assert.match(out.message.content, /^\[cache\] miss: 139k re-written .* after a thinking level change to high\. /);
		assert.equal(await ext.fire("tool_result", result), undefined);
	});
	const text = (value: string, marked = false) => [{ type: "text", text: value, ...(marked ? { cache_control: { type: "ephemeral" } } : {}) }];
	for (const [name, second, cause] of [
		["names an earlier request message that changed", [{ role: "user", content: text("a") }, { role: "user", content: text("b") }, { role: "assistant", content: text("c", true) }], "a change to request message 2 (user)"],
		["ignores a string message that became a one-block array with the marker", [{ role: "user", content: text("a") }, { role: "user", content: text("r", true) }, { role: "assistant", content: text("c", true) }], "cause unknown"],
		["names a change inside tool arguments named cache_control", [{ role: "user", content: text("a") }, { role: "user", content: [{ type: "tool_use", input: { cache_control: "y" } }] }], "a change to request message 2 (user)"],
		["ignores a cache marker that moved to the newest message", [{ role: "user", content: text("a") }, { role: "user", content: text("r") }, { role: "assistant", content: text("c", true) }], "cause unknown"],
	] as const) {
		test(`${name} as the cause of a miss`, async () => {
			const ext = await loadExtension("cache-miss-notice");
			ext.ctx.sessionManager.getBranch = () => [{ type: "message", message: assistant(100_000, 40_000, 0) }] as never;
			await ext.fire("before_provider_request", { payload: { system: "s", messages: [{ role: "user", content: text("a") }, { role: "user", content: name.includes("tool arguments") ? [{ type: "tool_use", input: { cache_control: "x" } }] : name.includes("string") ? "r" : text("r", true) }] } });
			await ext.fire("before_provider_request", { payload: { system: "s", messages: second } });
			await ext.fire("message_end", { message: assistant(1_000, 140_000, 60_000) });
			assert.match((await ext.fire("tool_result", result)).content[1].text, new RegExp(` after ${cause.replace(/[()]/g, "\\$&")}\\. `));
		});
	}
});
