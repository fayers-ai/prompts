import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, test } from "vitest";
import { tempDir, useEnv } from "./helpers.ts";
import { Background } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { pastSummary } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/summary.ts";
import { Registry } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { actualsFile, backfillActuals, fillTaskChars, recordActual } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/actuals.ts";

let state: string;
let agent: string;
useEnv(() => ({ XDG_STATE_HOME: (state = tempDir("state")), PI_CODING_AGENT_DIR: (agent = tempDir("agent")) }));
const recordTaskText = () => {
	fs.mkdirSync(path.join(agent, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agent, "pi-context", "forks.json"), '{"etaRecordTaskText":true}');
};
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
		assert.deepEqual({ ...row, wallMs: row.wallMs >= 5000, ts: typeof row.ts }, { ts: "number", run: "a", taskChars: 1, key: { type: "reviewer", typeSource: "role", role: "writer", agent: "reviewer", model: null }, outcome: "done", turns: 3, tokens: { input: 1, output: 2, cacheRead: 3, cacheWrite: 4 }, wallMs: true, estimate: null });
	});

	test("a resumed fork records the wall time of its last segment only", () => {
		recordActual({ id: "r", name: "r", role: "writer", state: "done", task: "t", firstStartedAt: 0, startedAt: 1000, endedAt: 2000 });
		assert.equal(rows()[0].wallMs, 1000);
	});

	test("a long task is stored cut to 2000 characters and taskChars keeps its full length when recording the task text is on", () => {
		recordTaskText();
		registry.start({ id: "c", name: "c", role: "writer", state: "running", task: "x".repeat(5000), startedAt: Date.now() - 5000, turnsUsed: 3 });
		background.finish({ isIdle: () => true }, "c", { state: "done", outcome: "done" }, "OUTCOME done ref:rc");
		const row = rows().find((r) => r.run === "c");
		assert.deepEqual([row.task.length, row.taskChars], [2000, 5000]);
	});

	test("a fork's task text is left out of its row when recording it is off", () => {
		background.finish({ isIdle: () => true }, "a", { state: "done", outcome: "done" }, "OUTCOME done ref:rc");
		assert.equal("task" in rows()[0], false);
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
	test("a row records the task length, turn limit and owner of its run, and omits them where the run has none", () => {
		recordActual({ id: "o", name: "o", role: "writer", state: "done", task: "twelve chars", turnLimit: 30, owner: "lead", firstStartedAt: 0, startedAt: 1000, endedAt: 2000 });
		recordActual({ id: "p", name: "p", role: "writer", state: "done", task: "t", firstStartedAt: 0, startedAt: 1000, endedAt: 2000 });
		const [full, bare] = rows();
		assert.deepEqual([full.taskChars, full.turnLimit, full.owner], [12, 30, "lead"]);
		assert.deepEqual(["taskChars" in bare, "turnLimit" in bare, "owner" in bare], [true, false, false]);
	});

	test("the task-chars fill appends the task length of each session without one, from the first user message after its first Task: , and nothing for warm or known runs", async () => {
		const agentDir = tempDir("agent");
		const sessions = path.join(agentDir, "sessions", "pi-context");
		fs.mkdirSync(sessions, { recursive: true });
		const session = (id: string, mode: string, text: unknown) => fs.writeFileSync(path.join(sessions, `push-${id}.jsonl`), jsonl([{ type: "session", id: `uuid-of-${id}`, timestamp: "2026-01-01T00:00:00.000Z", piContextForkInfo: { role: "reader", mode } }, { type: "message", id: "1", message: { role: "user", content: text } }, { type: "message", id: "2", message: { role: "user", content: "Task: ignored" } }]));
		session("cold", "cold", "intro Task: inner Task: abcde");
		session("refs", "cold", "intro Task: abc\n\nText of ref rc-1:\nlong body Task: x");
		session("wide", "cold", "Task: \u00e9\u20ac\u{1F600}");
		session("blocks", "cold", [{ type: "text", text: "Task: xyz" }]);
		session("warm", "warm", "Task: warm");
		session("known", "cold", "Task: known");
		session("done", "cold", "Task: done");
		const split = (pad: number) => jsonl([{ type: "session", id: "uuid-of-split", timestamp: "2026-01-01T00:00:00.000Z", piContextForkInfo: { role: "reader", mode: "cold" }, pad: "p".repeat(pad) }, { type: "message", id: "1", message: { role: "user", content: "Task: ab\u{1F600}cd" } }]);
		const at = Buffer.from(split(0)).indexOf("\u{1F600}");
		fs.writeFileSync(path.join(sessions, "push-split.jsonl"), split(65534 - at));
		fs.writeFileSync(path.join(sessions, "other-unwanted.jsonl"), "not json\n");
		fs.appendFileSync(path.join(sessions, "push-cold.jsonl"), "not json after the first user message\n");
		const actual = (run: string, extra = {}) => ({ ts: 2000000000000, run, key: { type: "t", typeSource: null, role: "reader", agent: null, model: null }, outcome: null, turns: 1, tokens: {}, wallMs: 1, estimate: null, ...extra });
		fs.mkdirSync(path.dirname(actualsFile()), { recursive: true });
		fs.writeFileSync(actualsFile(), jsonl(["cold", "refs", "wide", "split", "blocks", "warm", "known"].map((run) => actual(run)).concat(actual("done", { taskChars: 4 }))));
		const sizes = path.join(path.dirname(actualsFile()), "task-chars.jsonl");
		fs.writeFileSync(sizes, jsonl([{ run: "known", taskChars: 5 }]));
		assert.equal(await fillTaskChars(agentDir), 5);
		assert.equal(await fillTaskChars(agentDir), 0);
		assert.deepEqual(fs.readFileSync(sizes, "utf8").trim().split("\n").map((line) => JSON.parse(line)), [{ run: "known", taskChars: 5 }, { run: "cold", taskChars: 17 }, { run: "refs", taskChars: 3 }, { run: "wide", taskChars: 4 }, { run: "split", taskChars: 6 }, { run: "blocks", taskChars: 3 }]);
	});

	test("the task-chars fill measures the task after a session summary that holds Task: , and skips a session file it cannot parse", async () => {
		const agentDir = tempDir("eta-fill-summary-");
		const sessions = path.join(agentDir, "sessions", "pi-context");
		fs.mkdirSync(sessions, { recursive: true });
		const session = (id: string, text: string) => fs.writeFileSync(path.join(sessions, `push-${id}.jsonl`), jsonl([{ type: "session", id: `uuid-of-${id}`, timestamp: "2026-01-01T00:00:00.000Z", piContextForkInfo: { role: "reader", mode: "cold" } }, { type: "message", id: "1", message: { role: "user", content: text } }]));
		session("resume", `${pastSummary("did Task: x and Task: yy")}Task: real`);
		session("cold", "Summary of the session you fork from:\nit had a Task: line\n\nTask: abc");
		fs.writeFileSync(path.join(sessions, "push-bad.jsonl"), '{"type":"session"\n');
		const actual = (run: string) => ({ ts: 2000000000000, run, key: { type: "t", typeSource: null, role: "reader", agent: null, model: null }, outcome: null, turns: 1, tokens: {}, wallMs: 1, estimate: null });
		fs.mkdirSync(path.dirname(actualsFile()), { recursive: true });
		fs.writeFileSync(actualsFile(), jsonl(["bad", "resume", "cold"].map(actual)));
		assert.equal(await fillTaskChars(agentDir), 2);
		const sizes = path.join(path.dirname(actualsFile()), "task-chars.jsonl");
		assert.deepEqual(fs.readFileSync(sizes, "utf8").trim().split("\n").map((line) => JSON.parse(line)), [{ run: "resume", taskChars: 4 }, { run: "cold", taskChars: 3 }]);
	});
});
