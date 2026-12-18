import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "vitest";
import { inlinePoints, inlineRatio } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/measure/inline.ts";
import { measure, MIN_SAMPLES, runMeasure } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/measure/measured.ts";

const reply = (model: string, input: number, cost: number) => ({ type: "message", message: { role: "assistant", provider: "p", model, usage: { input, cacheRead: 5, cost: { total: cost } } } });
const text = (...entries: object[]) => entries.map((e) => JSON.stringify(e)).join("\n");

test("a main session gives one point per priced reply, grouped by model", () => {
	assert.deepEqual(inlinePoints(text({ type: "session" }, reply("m", 10, 1), reply("m", 20, 2), reply("n", 30, 3))), { "p/m": [{ start: 15, cost: 1 }, { start: 25, cost: 2 }], "p/n": [{ start: 35, cost: 3 }] });
});

test("a fork accounting session and unparsable text give no points", () => {
	assert.deepEqual(inlinePoints(text({ type: "session", piContextForkInfo: { role: "explore", mode: "warm", model: "p/m" } }, reply("m", 10, 1))), {});
	assert.deepEqual(inlinePoints("not json"), {});
});

test("the ratio is warm cost over the inline cost of the same calls at the same start", () => {
	const points = Array.from({ length: 40 }, (_, i) => ({ start: 1000 * (i + 1), cost: 0.1 + 0.0001 * 1000 * (i + 1) }));
	const warms = Array.from({ length: 20 }, (_, i) => ({ start: 1000 * (i + 1), calls: 4, cost: 4 * (0.1 + 0.0001 * 1000 * (i + 1)) * 1.5 }));
	assert.ok(Math.abs((inlineRatio(warms, points) ?? 0) - 1.5) < 1e-9);
});

test("too few points or warm samples give no ratio", () => {
	const points = Array.from({ length: MIN_SAMPLES }, (_, i) => ({ start: 1000 * (i + 1), cost: 1 + i }));
	const warms = Array.from({ length: MIN_SAMPLES }, (_, i) => ({ start: 1000 * (i + 1), calls: 2, cost: 2 }));
	assert.notEqual(inlineRatio(warms, points), undefined);
	assert.equal(inlineRatio(warms, points.slice(1)), undefined);
	assert.equal(inlineRatio(warms.slice(1), points), undefined);
});

test("measure stores the ratio for a key with enough inline points", () => {
	const samples = [
		...Array.from({ length: 20 }, (_, i) => ({ model: "p/m", role: "explore", mode: "warm", sample: { start: 1000 * (i + 1), cost: 2 * (0.1 + 0.0001 * 1000 * (i + 1)), calls: 2 } })),
		...Array.from({ length: 20 }, () => ({ model: "p/m", role: "explore", mode: "cold", sample: { start: 0, cost: 10, calls: 2 } })),
	];
	const points = { "p/m": Array.from({ length: 40 }, (_, i) => ({ start: 1000 * (i + 1), cost: 0.1 + 0.0001 * 1000 * (i + 1) })) };
	assert.ok(Math.abs((measure(samples, () => undefined, points)["p/m"].explore.ratio ?? 0) - 1) < 1e-9);
	assert.equal(measure(samples, () => undefined)["p/m"].explore.ratio, undefined);
});

test("runMeasure reads main sessions beside the fork sessions", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "inline-"));
	try {
		const sessions = path.join(dir, "sessions", "pi-context");
		const project = path.join(dir, "sessions", "--proj--");
		fs.mkdirSync(sessions, { recursive: true });
		fs.mkdirSync(project);
		for (let i = 1; i <= 20; i++) {
			const fork = (mode: string, start: number, cost: number) => fs.writeFileSync(path.join(sessions, `${mode}${i}.jsonl`), text({ type: "session", piContextForkInfo: { role: "explore", mode, model: "p/m", ...(mode === "cold" && { summary: 0 }) } }, { type: "message", message: { role: "assistant", usage: { input: start, cost: { total: cost } } } }));
			fork("warm", 1000 * i, 0.1 + 0.0001 * 1000 * i);
			fork("cold", 0, 10);
		}
		fs.writeFileSync(path.join(project, "main.jsonl"), text({ type: "session" }, ...Array.from({ length: 30 }, (_, i) => reply("m", 1000 * (i + 1), 0.1 + 0.0001 * 1000 * (i + 1)))));
		assert.equal(await runMeasure(dir, sessions, () => undefined), true);
		const stored = JSON.parse(fs.readFileSync(path.join(dir, "pi-context", "forks.json"), "utf8"));
		assert.ok(Math.abs(stored.measured["p/m"].explore.ratio - 1) < 0.01);
	} finally { fs.rmSync(dir, { recursive: true }); }
});
