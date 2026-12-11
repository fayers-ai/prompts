import assert from "node:assert/strict";
import { test } from "node:test";
import { INHERITED_STEER, watchInherited } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/steer/inherited-compact.ts";

function fakeChild(inherited: number, writes: boolean) {
	const steered: string[] = [];
	let listener: ((record: any) => void) | undefined;
	watchInherited("none", { steer: async (text) => void steered.push(text), watch: (watcher) => ((listener = watcher), () => undefined) }, inherited, writes);
	const calls = async (count: number) => {
		for (let i = 0; i < count; i++) listener?.({ type: "message_end", message: { role: "assistant", usage: { input: 1 } } });
		await new Promise((done) => setImmediate(done));
	};
	return { steered, calls };
}

test("steers a writer with a large inherited context at call 10, once", async () => {
	const { steered, calls } = fakeChild(30_000, true);
	await calls(9);
	assert.deepEqual(steered, []);
	await calls(5);
	assert.deepEqual(steered, [INHERITED_STEER]);
});

test("does not steer a small inherited context", async () => {
	const { steered, calls } = fakeChild(20_000, true);
	await calls(12);
	assert.deepEqual(steered, []);
});

test("does not steer a reader, which expects too few calls left", async () => {
	const { steered, calls } = fakeChild(90_000, false);
	await calls(12);
	assert.deepEqual(steered, []);
});
