import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fit, measure, MIN_SAMPLES, runMeasure, sampleOf, storeMeasured, warmCutoff, measuredCalls } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/measure/measured.ts";
import { startCosts } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/price.ts";
import { tableFile } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/table.ts";
import { type ForkInfo, retainSession } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/usage-sessions.ts";
import { tempDir, useEnv } from "../helpers.ts";

useEnv(() => ({ XDG_STATE_HOME: tempDir("state") }));

const sample = (model: string, role: string, mode: string, start: number, cost: number, calls = 5) => ({ model, role, mode, sample: { start, cost, calls } });
const line = (a: number, b: number, n: number, model = "p/m", role = "explore") => Array.from({ length: n }, (_, i) => sample(model, role, "warm", 1000 * (i + 1), a + b * 1000 * (i + 1)));
const colds = (cost: number, n: number, role = "explore", model = "p/m") => Array.from({ length: n }, () => sample(model, role, "cold", 0, cost));

test("fit recovers a and b of an exact line", () => {
	const got = fit(line(0.5, 0.001, 5).map((s) => s.sample));
	assert.ok(got && Math.abs(got.a - 0.5) < 1e-9 && Math.abs(got.b - 0.001) < 1e-12);
});

test("the cutoff is (cold mean - a) / b", () => {
	const got = measure([...line(0.5, 0.001, 20), ...colds(10.5, 20)], () => undefined);
	assert.equal(got["p/m"].explore.cutoff, 10_000);
	assert.equal(got["p/m"].explore.calls, 5);
});

test("the cutoff is clamped to half the window and to zero", () => {
	assert.equal(measure([...line(0.5, 0.001, 20), ...colds(10.5, 20)], () => 12_000)["p/m"].explore.cutoff, 6000);
	assert.equal(measure([...line(5, 0.001, 20), ...colds(1, 20)], () => 200_000)["p/m"].explore.cutoff, 0);
});

test("a key with too few warm or cold samples has no measure", () => {
	assert.deepEqual(measure([...line(0.5, 0.001, MIN_SAMPLES - 1), ...colds(1, 30)], () => undefined), {});
	assert.deepEqual(measure([...line(0.5, 0.001, 30), ...colds(1, MIN_SAMPLES - 1)], () => undefined), {});
});

test("cold samples on another model do not count", () => {
	assert.deepEqual(measure([...line(0.5, 0.001, 20), ...colds(10.5, 20, "explore", "p/cheap")], () => undefined), {});
});

test("a retained session is a sample, and one without fork info is not", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "measured-"));
	try {
		const reply = (id: string, parentId: string | null) => ({ type: "message", id, parentId, message: { role: "assistant", usage: { input: 10, cacheRead: 5, cost: { total: 2 } } } });
		const source = path.join(dir, "seed.jsonl");
		fs.writeFileSync(source, [{ type: "session", id: "s", cwd: dir }, reply("a", null), reply("b", "a")].map((e) => JSON.stringify(e)).join("\n") + "\n");
		const text = async (name: string, info?: ForkInfo) => fs.readFileSync((await retainSession(source, name, undefined, dir, info)).usage, "utf8");
		assert.equal(sampleOf(await text("bare.jsonl")), undefined);
		assert.deepEqual(sampleOf(await text("warm.jsonl", { role: "explore", mode: "warm", model: "p/m:high" })), { model: "p/m", role: "explore", mode: "warm", sample: { start: 15, cost: 4, calls: 2 } });
		assert.deepEqual(sampleOf(await text("cold.jsonl", { role: "explore", mode: "cold", model: "p/m", summary: 1.5 })), { model: "p/m", role: "explore", mode: "cold", sample: { start: 15, cost: 5.5, calls: 2 } });
		assert.equal(sampleOf(await text("explicit.jsonl", { role: "explore", mode: "cold", model: "p/cheap" })), undefined);
	} finally { fs.rmSync(dir, { recursive: true }); }
});

test("startCosts uses measured calls instead of the constant", () => {
	const price = { input: 1, output: 1, cacheRead: 1, cacheWrite: 1 };
	const [base, more] = [startCosts(price, 1_000_000, false), startCosts(price, 1_000_000, false, 30)];
	assert.equal(base?.warm, 11);
	assert.equal(more?.warm, 31);
});

test("runMeasure stores once per day, keeps other keys, and readers fall back without a measure", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "measured-"));
	const prior = process.env.PI_CODING_AGENT_DIR;
	process.env.PI_CODING_AGENT_DIR = dir;
	try {
		const sessions = path.join(dir, "s");
		fs.mkdirSync(sessions);
		fs.mkdirSync(path.join(dir, "pi-context"));
		fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), JSON.stringify({ warmForkMaxTokens: 1234 }));
		const write = (i: number, mode: string, start: number, cost: number) => fs.writeFileSync(path.join(sessions, `${mode}${i}.jsonl`), [{ type: "session", piContextForkInfo: { role: "explore", mode, model: "p/m", ...(mode === "cold" && { summary: 0.5 }) } }, { type: "message", message: { role: "assistant", usage: { input: start, cost: { total: cost } } } }].map((e) => JSON.stringify(e)).join("\n"));
		for (let i = 1; i <= 20; i++) { write(i, "warm", 1000 * i, 0.5 + 0.001 * 1000 * i); write(i, "cold", 0, 10); }
		assert.equal(warmCutoff("p/m", "explore"), 1234);
		assert.equal(await runMeasure(dir, sessions, () => undefined), true);
		assert.equal(await runMeasure(dir, sessions, () => undefined), false);
		const stored = JSON.parse(fs.readFileSync(path.join(dir, "pi-context", "forks.json"), "utf8"));
		assert.equal(stored.warmForkMaxTokens, 1234);
		assert.equal(warmCutoff("p/m", "explore"), 10_000);
		assert.equal(warmCutoff("p/m", "write"), 1234);
		assert.equal(measuredCalls("p/m", "explore"), 1);
		assert.equal(measuredCalls("p/m", "write"), undefined);
		storeMeasured(dir, {});
		assert.deepEqual(fs.readdirSync(path.join(dir, "pi-context")).filter((n) => n.endsWith(".tmp")), []);
	} finally {
		if (prior === undefined) delete process.env.PI_CODING_AGENT_DIR; else process.env.PI_CODING_AGENT_DIR = prior;
		fs.rmSync(dir, { recursive: true });
	}
});

test("measuredCalls reads the typical calls from the ETA table before the measure", () => {
	fs.mkdirSync(path.dirname(tableFile()), { recursive: true });
	fs.writeFileSync(tableFile(), JSON.stringify({ version: 1, checkpoints: [0], rows: {}, calls: { '["explore","p/m"]': { runs: 5, p50: 7, p80: 9 } } }));
	assert.equal(measuredCalls("p/m:high", "explore"), 7);
	assert.equal(measuredCalls("p/m", "write"), undefined);
});

test("runMeasure does not read a session without fork info or one over the size cap", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "measured-big-"));
	const sessions = path.join(dir, "s");
	fs.mkdirSync(sessions);
	const plain = path.join(sessions, "plain.jsonl");
	const huge = path.join(sessions, "huge.jsonl");
	fs.writeFileSync(plain, `${JSON.stringify({ type: "session" })}\n${JSON.stringify({ type: "message" })}\n`);
	fs.writeFileSync(huge, `${JSON.stringify({ type: "session", piContextForkInfo: { role: "explore", mode: "warm", model: "p/m" } })}\n`);
	fs.truncateSync(huge, 17 * 1024 * 1024);
	const read: string[] = [];
	const original = fs.promises.readFile;
	(fs.promises as { readFile: unknown }).readFile = (file: string, ...rest: unknown[]) => { read.push(String(file)); return (original as (...a: unknown[]) => Promise<unknown>)(file, ...rest); };
	try {
		assert.equal(await runMeasure(dir, sessions, () => undefined), true);
	} finally {
		(fs.promises as { readFile: unknown }).readFile = original;
		fs.rmSync(dir, { recursive: true });
	}
	assert.deepEqual(read, []);
});
