import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { forksAgentDir, useEnv } from "../../helpers.ts";
import { TRIM_STEER, rebaseTrim, watchContext } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/steer/context-trim.ts";
import { TRIM_STEP_TOKENS } from "../config/settings-defaults.ts";
import { Registry } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

/** Fork `a` of `role` watched against a 100-token limit, with `turn(tokens)` ending an assistant turn at that context size. */
function forkAs(role: string, base?: number) {
	const registry = new Registry();
	registry.start({ id: "a", name: "a", role, state: "running", task: "t", startedAt: 1 });
	const steered: string[] = [];
	let listener: ((record: any) => void) | undefined;
	watchContext(registry, "a", { steer: async (text) => void steered.push(text), watch: (watcher) => ((listener = watcher), () => (listener = undefined)) }, 100, base);
	const turn = async (tokens: number) => (listener?.({ type: "message_end", message: { role: "assistant", content: [], usage: { input: tokens, output: 0, cacheRead: 0, cacheWrite: 0 } } }), await new Promise((done) => setImmediate(done)));
	const emit = (record: any) => listener?.(record);
	return { steered, turn, emit };
}

test("a reader is steered to trim its context at the limit, and again each step it grows past the last steer", async () => {
	const { steered, turn } = forkAs("reader");
	await turn(99);
	assert.deepEqual(steered, []);
	await turn(150);
	await turn(150 + TRIM_STEP_TOKENS - 1);
	assert.deepEqual(steered, [TRIM_STEER]);
	await turn(150 + TRIM_STEP_TOKENS);
	assert.deepEqual(steered, [TRIM_STEER, TRIM_STEER]);
});

test("a fork that starts above the limit is not steered until its start plus a step", async () => {
	const { steered, turn } = forkAs("reader", 48_000);
	await turn(48_000 + TRIM_STEP_TOKENS - 1);
	assert.deepEqual(steered, []);
	await turn(48_000 + TRIM_STEP_TOKENS);
	assert.deepEqual(steered, [TRIM_STEER]);
});

test("a cold fork whose first turn is over the limit is not steered until it grows a step", async () => {
	const { steered, turn } = forkAs("reader", 0);
	await turn(150);
	await turn(150 + TRIM_STEP_TOKENS - 1);
	assert.deepEqual(steered, []);
	await turn(150 + TRIM_STEP_TOKENS);
	assert.deepEqual(steered, [TRIM_STEER]);
});

test("rebaseTrim moves the limit to the new context plus a step", async () => {
	const { steered, turn } = forkAs("reader");
	rebaseTrim("a", 1_000);
	await turn(1_000 + TRIM_STEP_TOKENS - 1);
	assert.deepEqual(steered, []);
	await turn(1_000 + TRIM_STEP_TOKENS);
	assert.deepEqual(steered, [TRIM_STEER]);
});

test("a compaction by the fork moves the limit to the first context measured after it plus a step", async () => {
	const { steered, turn, emit } = forkAs("reader");
	emit({ type: "tool_execution_end", toolName: "compact_now", isError: false });
	await turn(1_000);
	await turn(1_000 + TRIM_STEP_TOKENS - 1);
	assert.deepEqual(steered, []);
	await turn(1_000 + TRIM_STEP_TOKENS);
	assert.deepEqual(steered, [TRIM_STEER]);
});

describe("with trimStepTokens in forks.json", () => {
	useEnv(() => ({ PI_CODING_AGENT_DIR: forksAgentDir({ trimStepTokens: 5 }) }));

	test("a fork is steered again once its context grows that many tokens", async () => {
		const { steered, turn } = forkAs("reader");
		await turn(150);
		await turn(155);
		assert.deepEqual(steered, [TRIM_STEER, TRIM_STEER]);
	});
});
