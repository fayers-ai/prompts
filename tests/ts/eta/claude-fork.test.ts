import assert from "node:assert/strict";
import { test } from "vitest";
import { newRepo } from "../merge-helpers.ts";
import { load } from "../mods/agents/fork-stub.ts";

const TABLE_FILE = "/state/llm-prompts/eta/table.json";
const SPREAD = (p50: number, p80: number) => ({ p50, p80 });
const table = JSON.stringify({ version: 1, checkpoints: [0, 2], rows: { '["role","writer"]': { runs: 9, at: { "0": { minutes: SPREAD(12.4, 20), turns: SPREAD(40, 60), tokens: SPREAD(1_200_000, 2_000_000) }, "2": { minutes: SPREAD(6.4, 10), turns: SPREAD(38, 58), tokens: SPREAD(600_000, 1_000_000) } } } } });

test("a Claude Code fork shows its ETA in the fork list and the status line, and over p80 once it ran past the p80 minutes", async () => {
	const { fork, list, status, setNow } = await load(newRepo(), { [TABLE_FILE]: table });
	await fork({ name: "fix-a", task: "Fix it.", role: "writer" });
	assert.match((await list()).result, /^fix-a \[writer\] running .*eta ~12-20m ~1\.2M$/m);
	assert.match(await status(), /eta ~12-20m ~1\.2M/);
	setNow(21 * 60_000);
	assert.match((await list()).result, /eta over p80$/m);
	assert.match(await status(), /eta over p80/);
});

test("a Claude Code fork shows one number where p50 and p80 minutes round the same", async () => {
	const close = JSON.parse(table);
	close.rows['["role","writer"]'].at["0"].minutes = SPREAD(12.4, 12.45);
	const { fork, list } = await load(newRepo(), { [TABLE_FILE]: JSON.stringify(close) });
	await fork({ name: "fix-a", task: "Fix it.", role: "writer" });
	assert.match((await list()).result, /^fix-a \[writer\] running .*eta ~12m ~1\.2M$/m);
});

test("a Claude Code fork's ETA moves between checkpoints as its turns go up", async () => {
	const files: Record<string, string> = { [TABLE_FILE]: table };
	const { fork, finish, resume, list } = await load(newRepo(), files);
	await fork({ name: "fix-a", task: "Fix it.", role: "writer" });
	await finish("agent1");
	await resume({ name: "fix-a", task: "Go on." });
	assert.match((await list()).result, /^fix-a \[writer\] running .*eta ~9-15m ~900k$/m);
});

test("a resumed Claude Code fork records the task of the resume", async () => {
	const files: Record<string, string> = { [TABLE_FILE]: table };
	const { fork, finish, resume } = await load(newRepo(), files, 0, undefined, true);
	await fork({ name: "fix-a", task: "Fix it.", role: "writer" });
	await finish("agent1");
	await resume({ name: "fix-a", task: "Go on." });
	await finish("agent1");
	const progress = JSON.parse(files["/state/llm-prompts/eta/running/agent1.json"]);
	assert.deepEqual([progress.task, progress.taskChars], ["Go on.", 6]);
});

test("a Claude Code fork stores a long task cut to 2000 characters and keeps its full length", async () => {
	const files: Record<string, string> = { [TABLE_FILE]: table };
	const { fork, finish } = await load(newRepo(), files, 1000, undefined, true);
	await fork({ name: "fix-a", task: "x".repeat(5000), role: "writer" });
	await finish("agent1", "done", { input_tokens: 1, output_tokens: 2, cache_read_input_tokens: 3, cache_creation_input_tokens: 4 });
	const progress = JSON.parse(files["/state/llm-prompts/eta/running/agent1.json"]);
	assert.deepEqual([progress.task.length, progress.taskChars], [2000, 5000]);
});

test("a Claude Code fork keeps its key, turns and tokens in a progress file for the actuals row", async () => {
	const files: Record<string, string> = { [TABLE_FILE]: table };
	const { fork, finish } = await load(newRepo(), files, 1000);
	await fork({ name: "fix-a", task: "Fix it.", role: "writer" });
	await finish("agent1", "done", { input_tokens: 1, output_tokens: 2, cache_read_input_tokens: 3, cache_creation_input_tokens: 4 });
	assert.deepEqual(JSON.parse(files["/state/llm-prompts/eta/running/agent1.json"]), {
		key: { type: "fix", typeSource: "branch", role: "writer", agent: null, model: "m" },
		startedAt: 1000,
		turns: 1,
		taskChars: 7,
		outcome: "done",
		estimate: 12.4,
		tokens: { input: 1, output: 2, cacheRead: 3, cacheWrite: 4 },
	});
});

test("a Claude Code fork stores its task text only when recording it is on", async () => {
	for (const [on, expected] of [[false, undefined], [true, "Fix it."]] as const) {
		const files: Record<string, string> = { [TABLE_FILE]: table };
		const { fork, finish } = await load(newRepo(), files, 1000, undefined, on);
		await fork({ name: "fix-a", task: "Fix it.", role: "writer" });
		await finish("agent1");
		const progress = JSON.parse(files["/state/llm-prompts/eta/running/agent1.json"]);
		assert.deepEqual([progress.task, progress.taskChars], [expected, 7]);
	}
});
