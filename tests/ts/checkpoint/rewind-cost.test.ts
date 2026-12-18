import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { BYTES_PER_TOKEN } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/tokens.ts";
import { forksAgentDir, loadExtension, useEnv } from "../helpers.ts";

const model = { api: "anthropic-messages", cost: { input: 3, output: 15, cacheRead: 0.3, cacheWrite: 3.75 } };
const tokens = (count: number) => [{ type: "text", text: "x".repeat(count * BYTES_PER_TOKEN) }];
const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

/** A session with `before` tokens ahead of a mark made `minutes` ago, then six 1000-token calls, and `users` user messages among them. */
function branch(before: number, minutes: number, users = 0) {
	const entries: object[] = [
		{ id: "u0", type: "message", message: { role: "user", content: tokens(before) } },
		{ id: "a1", type: "message", message: { role: "assistant", content: [{ type: "toolCall", id: "c1", name: "checkpoint", arguments: { action: "mark" } }] } },
		{ id: "r1", type: "message", timestamp: ago(minutes), message: { role: "toolResult", toolCallId: "c1", toolName: "checkpoint", content: tokens(0), details: { action: "mark", name: "m1" } } },
	];
	for (let i = 2; i < 8; i++)
		entries.push(
			{ id: `a${i}`, type: "message", message: { role: "assistant", content: [{ type: "toolCall", id: `c${i}`, name: "bash", arguments: {} }] } },
			{ id: `r${i}`, type: "message", message: { role: "toolResult", toolCallId: `c${i}`, toolName: "bash", content: tokens(1000) } },
		);
	for (let i = 0; i < users; i++) entries.push({ id: `s${i}`, type: "message", message: { role: "user", content: "steer" } });
	return entries;
}

async function load(entries: object[]) {
	const ext = await loadExtension("checkpoint", { agentDir: forksAgentDir({ ceilingTokens: 120_000 }), pi: { getSettings: () => ({}) } });
	const sessionManager = { getBranch: () => entries, getLeafId: () => null, buildSessionProjection: () => ({ entries: entries.map((e: any) => ({ sourceEntry: e, messages: [e.message] })) }) };
	return { ext, ctx: ext.makeCtx({ sessionManager: sessionManager as any, model: model as any, modelRegistry: { getApiKeyAndHeaders: async () => ({ ok: true }) } as any }) };
}

describe("checkpoint rewind cost", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_HERDSMAN_MAILBOX: undefined, PI_CACHE_RETENTION: undefined, AWS_BEDROCK_FORCE_CACHE: undefined });

	const nudges = async (entries: object[]) => {
		const { ext, ctx } = await load(entries);
		const out = await ext.fire("tool_result", { toolName: "bash", toolCallId: "cx", input: {}, content: tokens(10), isError: false }, ctx);
		return (out?.content ?? []).some((block: { text?: string }) => block.text?.startsWith("[checkpoint] rewind"));
	};
	const rewind = async (entries: object[], force?: boolean) => {
		const { ext, ctx } = await load(entries);
		return ext.tools.checkpoint.execute("cx", { action: "rewind", target: "m1", summary: "S", force }, undefined, undefined, ctx);
	};

	test("the nudge counts the messages before a target whose cache has lapsed as written again", async () => {
		assert.equal(await nudges(branch(30_000, 1)), true);
		assert.equal(await nudges(branch(30_000, 10)), false, "a five minute cache entry has lapsed");
		process.env.PI_CACHE_RETENTION = "long";
		assert.equal(await nudges(branch(30_000, 10)), true, "a one hour cache entry is still live");
		assert.equal(await nudges(branch(30_000, 90)), false);
	});

	test("a rewind that costs more in cache writes than it saves fails with its costs, unless forced", async () => {
		assert.equal((await rewind(branch(30_000, 1))).details.target, "m1");
		await assert.rejects(rewind(branch(30_000, 10)), /costs more than it saves: it writes ~30K tokens .*cache before the target has lapsed.*force: true/);
		await assert.rejects(rewind(branch(30_000, 10)), /same summary.*summary is still usable/s);
		assert.equal((await rewind(branch(30_000, 10), true)).details.target, "m1");
		await assert.rejects(rewind(branch(30_000, 1, 20)), /cache before the target has lapsed/, "kept messages push the target past the provider's lookback");
	});
});
