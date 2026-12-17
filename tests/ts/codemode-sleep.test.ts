import assert from "node:assert/strict";
import { test, vi } from "vitest";

vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
vi.doMock("typebox", () => ({ Type: new Proxy({}, { get: () => () => ({}) }) }));
const { default: register } = await import("../../src/llm_prompts/prompts/pi/extensions/llm-prompts/codemode-sleep.ts");

let tool: any;
register({ registerTool: (t: unknown) => (tool = t) } as any);
const sleep = (signal?: AbortSignal) =>
	tool.execute("id", { ms: 500 }, signal).then((r: any) => r.content[0].text, (e: Error) => e.name);

test("sleeps for the given time", async () => {
	let result: string | undefined;
	const slept = sleep().then((r: string) => (result = r));
	vi.advanceTimersByTime(499);
	await new Promise(setImmediate);
	assert.equal(result, undefined);
	vi.advanceTimersByTime(1);
	assert.equal(await slept, "Slept 500 ms");
});

test("rejects when aborted", async () => {
	const ac = new AbortController();
	const aborted = sleep(ac.signal);
	ac.abort();
	assert.equal(await aborted, "AbortError");
});
