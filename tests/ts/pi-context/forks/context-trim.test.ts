import assert from "node:assert/strict";
import { test } from "node:test";
import { TRIM_STEER, watchContext } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/steer/context-trim.ts";
import { Registry } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

/** Fork `a` of `role` watched against a 100-token limit, with `turn(tokens)` ending an assistant turn at that context size. */
function forkAs(role: string) {
	const registry = new Registry();
	registry.start({ id: "a", name: "a", role, state: "running", task: "t", startedAt: 1 });
	const steered: string[] = [];
	let listener: ((record: any) => void) | undefined;
	watchContext(registry, "a", { steer: async (text) => void steered.push(text), watch: (watcher) => ((listener = watcher), () => (listener = undefined)) }, 100);
	const turn = async (tokens: number) => (listener?.({ type: "message_end", message: { role: "assistant", content: [], usage: { input: tokens, output: 0, cacheRead: 0, cacheWrite: 0 } } }), await new Promise((done) => setImmediate(done)));
	return { steered, turn };
}

test("only a writer is steered, once, to trim its context when it crosses the limit", async () => {
	const { steered, turn } = forkAs("writer");
	await turn(99);
	assert.deepEqual(steered, []);
	await turn(100);
	await turn(150);
	assert.deepEqual(steered, [TRIM_STEER]);
	const reader = forkAs("reader");
	await reader.turn(500);
	assert.deepEqual(reader.steered, []);
});
