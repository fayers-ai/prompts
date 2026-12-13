import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { forksAgentDir, loadExtension, makeEvents, useEnv } from "../helpers.ts";
import { newPaceState, paceNote, trackRate, type PaceSample } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/pace/note.ts";

const MINUTE = 60_000;
const LIMIT = 154_000;
const sample = (over: Partial<PaceSample> = {}): PaceSample => ({ at: 0, sigmaPerMin: 1_000_000, contextTokens: 100_000, contextPerMin: 6000, contextWindow: 200_000, ...over });

test("the rate is tokens per minute between the oldest and newest sample in the recent window", () => {
	const history: { at: number; tokens: number }[] = [];
	assert.equal(trackRate(history, 0, 1000), 0);
	assert.equal(trackRate(history, MINUTE, 3000), 2000);
	assert.equal(trackRate(history, 6 * MINUTE, 8000), 1000);
});

describe("context part", () => {
	test("shows once per band crossing, naming the time left", () => {
		const state = newPaceState();
		assert.equal(paceNote(state, sample({ contextTokens: 60_000 }), LIMIT, 0, [15, 5]), undefined);
		assert.equal(paceNote(state, sample({ contextTokens: 100_000 }), LIMIT, 0, [15, 5]), "[pace] Context 100K, +6K/min: limit 154K in ~9 min. Rewind finished detours now, or compact_now at the next task boundary.");
		assert.equal(paceNote(state, sample({ contextTokens: 110_000 }), LIMIT, 0, [15, 5]), undefined);
		assert.match(paceNote(state, sample({ contextTokens: 130_000 }), LIMIT, 0, [15, 5]) ?? "", /in ~4 min/);
		assert.equal(paceNote(state, sample({ contextTokens: 140_000 }), LIMIT, 0, [15, 5]), undefined);
	});

	test("re-arms when the context drops by 10% or more", () => {
		const state = newPaceState();
		paceNote(state, sample({ contextTokens: 130_000 }), LIMIT, 0, [15, 5]);
		assert.equal(paceNote(state, sample({ contextTokens: 120_000 }), LIMIT, 0, [15, 5]), undefined);
		assert.match(paceNote(state, sample({ contextTokens: 100_000 }), LIMIT, 0, [15, 5]) ?? "", /in ~9 min/);
	});

	test("stays quiet at a zero rate", () => {
		assert.equal(paceNote(newPaceState(), sample({ contextTokens: 150_000, contextPerMin: 0 }), LIMIT, 0, [15, 5]), undefined);
	});
});

describe("sigma part", () => {
	const quiet = { contextPerMin: 0 };

	test("shows a 50% change and caps repeats at once per 10 minutes", () => {
		const state = newPaceState();
		assert.equal(paceNote(state, sample({ ...quiet, sigmaPerMin: 1_200_000 }), LIMIT, 0, [15, 5]), undefined);
		assert.equal(paceNote(state, sample({ ...quiet, sigmaPerMin: 1_500_000 }), LIMIT, MINUTE, [15, 5]), undefined);
		assert.match(paceNote(state, sample({ ...quiet, sigmaPerMin: 2_500_000 }), LIMIT, 2 * MINUTE, [15, 5]) ?? "", /^\[pace\] \u03a3 2\.5M tokens\/min \(was 1\.2M\)\. Rewind/);
		assert.equal(paceNote(state, sample({ ...quiet, sigmaPerMin: 5_000_000 }), LIMIT, 5 * MINUTE, [15, 5]), undefined);
		assert.match(paceNote(state, sample({ ...quiet, sigmaPerMin: 5_000_000 }), LIMIT, 12 * MINUTE, [15, 5]) ?? "", /\u03a3 5\.0M tokens\/min \(was 2\.5M\)/);
	});

	test("stays quiet at a steady or zero rate", () => {
		const state = newPaceState();
		for (const sigmaPerMin of [1_000_000, 1_100_000, 1_000_000, 0]) assert.equal(paceNote(state, sample({ ...quiet, sigmaPerMin }), LIMIT, 20 * MINUTE, [15, 5]), undefined);
	});
});

const sized = (tokens: number) => ({ toolCallId: "c", toolName: "bash", input: {}, content: [{ type: "text", text: "x".repeat(tokens * 4) }], isError: false });
const ceilingLine = (out: any) => out?.content?.some((block: { text?: string }) => block.text?.includes("compact_now") && !block.text.startsWith("[pace]")) ?? false;
const paceLine = (out: any) => out?.content?.some((block: { text?: string }) => block.text?.startsWith("[pace]")) ?? false;
async function paceRun(steps: { context: number; sample?: object }[]) {
	const events = makeEvents();
	const ext = await loadExtension("checkpoint", { agentDir: forksAgentDir(), pi: { getSettings: () => ({}), events } as any });
	let tokens = 0;
	const ctx = ext.makeCtx({ getContextUsage: () => ({ tokens }) } as any);
	const outs = [];
	for (const { context, sample } of steps) {
		tokens = context;
		if (sample) events.emit("llm-prompts:pace", { at: 0, sigmaPerMin: 0, contextTokens: context, contextPerMin: 6000, contextWindow: 200_000, ...sample });
		outs.push(await ext.fire("tool_result", sized(0), ctx));
	}
	return outs;
}

describe("pace note", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("comes from the latest event and the ceiling reminder wins", async () => {
		const outs = await paceRun([{ context: 80_000, sample: {} }, { context: 80_000 }, { context: 165_000, sample: {} }, { context: 166_000, sample: {} }]);
		assert.deepEqual(outs.map(paceLine), [true, false, false, true]);
		assert.equal(ceilingLine(outs[2]), true);
		assert.match(outs[3].content.at(-1).text, /Context 166K, \+6K\/min: limit 160K in ~0 min/);
	});
});

describe("pace note in a delegate", () => {
	useEnv({ PI_CONTEXT_CHILD: "/handshake.json", PI_CONTEXT_CHECKPOINT_NUDGE: undefined });

	test("never shows", async () => assert.deepEqual((await paceRun([{ context: 100_000, sample: {} }])).map(paceLine), [false]));
});

