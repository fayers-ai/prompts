import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, test } from "node:test";
import { tempDir, useEnv } from "./helpers.ts";
import { Background } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { Registry } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { actualsFile, backfillActuals, finishedArgs, recordActual } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/actuals.ts";

let state: string;
useEnv(() => ({ XDG_STATE_HOME: (state = tempDir("state")) }));
const rows = () => fs.readFileSync(actualsFile(), "utf8").trim().split("\n").map((line) => JSON.parse(line));
const jsonl = (entries: unknown[]) => entries.map((entry) => JSON.stringify(entry)).join("\n") + "\n";

describe("task ETA actuals", () => {
	let registry: Registry;
	let background: Background;
	beforeEach(() => {
		registry = new Registry();
		background = new Background({ sendMessage: () => undefined, appendEntry: () => undefined } as any, registry);
		registry.start({ id: "a", name: "a", role: "writer", agent: "reviewer", state: "running", task: "t", startedAt: Date.now() - 5000, turnsUsed: 3 });
	});

	test("a finished fork appends one row with its key, outcome, turns, tokens and wall time", () => {
		background.finish({ isIdle: () => true }, "a", { state: "done", outcome: "done" }, "OUTCOME done ref:rc", undefined, { input: 1, output: 2, cacheRead: 3, cacheWrite: 4 });
		assert.equal(actualsFile(), path.join(state, "llm-prompts", "eta", "actuals.jsonl"));
		const [row, ...rest] = rows();
		assert.equal(rest.length, 0);
		assert.deepEqual({ ...row, wallMs: row.wallMs >= 5000, ts: typeof row.ts }, { ts: "number", run: "a", key: { type: "reviewer", typeSource: "role", role: "writer", agent: "reviewer", model: null }, outcome: "done", turns: 3, tokens: { input: 1, output: 2, cacheRead: 3, cacheWrite: 4 }, wallMs: true, estimate: null });
	});

	test("a resumed fork records the wall time of its last segment only", () => {
		recordActual({ id: "r", name: "r", role: "writer", state: "done", task: "t", firstStartedAt: 0, startedAt: 1000, endedAt: 2000 });
		assert.equal(rows()[0].wallMs, 1000);
	});

	test("the rebuild that sends the task_finished event gets the row and the fork mode the run started in", () => {
		const row = { ts: 1, run: "a", key: { type: "fix", typeSource: "work" as const, role: "writer", agent: null, model: null }, outcome: "done", turns: 1, tokens: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, wallMs: 1, estimate: null };
		const run = { id: "a", name: "a", role: "writer", state: "done", task: "t", startedAt: 0 } as const;
		assert.deepEqual(finishedArgs(row, run), ["--finished", JSON.stringify(row), "--fork-mode", "warm"]);
		assert.equal(finishedArgs(row, { ...run, model: "p/m" })[3], "cold");
		assert.equal(finishedArgs(row, { ...run, from: "b" })[3], "from");
	});

	test("a fork that resolved its key at start records that key and the estimate it showed", () => {
		const key = { type: "fix", typeSource: "work" as const, role: "writer", agent: null, model: "p/m" };
		registry.start({ id: "b", name: "b", role: "writer", eta: { key, minutes: 12, p80Minutes: 20 }, state: "running", task: "t", startedAt: Date.now() - 5000, turnsUsed: 3 });
		background.finish({ isIdle: () => true }, "b", { state: "done", outcome: "done" }, "OUTCOME done ref:rc");
		const row = rows()[0];
		assert.deepEqual([row.key, row.estimate], [key, 12]);
	});

	test("the backfill adds a row per accounting session with type unknown and skips sessions already added", async () => {
		const agentDir = tempDir("agent");
		const sessions = path.join(agentDir, "sessions", "pi-context");
		fs.mkdirSync(sessions, { recursive: true });
		const usage = { input: 1, output: 2, cacheRead: 3, cacheWrite: 4 };
		const assistant = (id: string, timestamp: string) => ({ type: "message", id, timestamp, message: { role: "assistant", usage } });
		fs.writeFileSync(path.join(sessions, "r.jsonl"), jsonl([{ type: "session", id: "s1", timestamp: "2026-01-01T00:00:00.000Z", piContextForkInfo: { role: "reader", mode: "warm", model: "m" } }, assistant("1", "2026-01-01T00:00:10.000Z"), assistant("2", "2026-01-01T00:00:20.000Z")]));
		assert.equal(await backfillActuals(agentDir), 1);
		assert.equal(await backfillActuals(agentDir), 0);
		assert.deepEqual(rows(), [{ ts: Date.parse("2026-01-01T00:00:20.000Z"), run: "s1", key: { type: "unknown", typeSource: null, role: "reader", agent: null, model: "m" }, outcome: null, turns: 2, tokens: { input: 2, output: 4, cacheRead: 6, cacheWrite: 8 }, wallMs: 20000, estimate: null }]);
	});
});
