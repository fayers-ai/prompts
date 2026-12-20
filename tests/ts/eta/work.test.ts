import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterEach, test } from "vitest";
import { tempDir, useEnv } from "../helpers.ts";
import { WRITER_ETA_KEY, writeTable } from "./table-file.ts";
import { load } from "../work/helpers.ts";

let state: string;
useEnv(() => ({ XDG_STATE_HOME: (state = tempDir("work-eta-state")), PI_CONTEXT_CHILD: undefined }));
const registry = Symbol.for("pi-context.registry");
afterEach(() => delete (globalThis as any)[registry]);

test("the work list and the expanded widget show the ETA of the fork that staffs an ask", async () => {
	writeTable(state);
	const { work, expand, lastWidget } = await load();
	await work({ action: "add", key: "bug", text: "fix it", type: "fix" });
	const forks = [{ name: "w", task: "t", work: "bug", state: "running", startedAt: Date.now(), turnsUsed: 0, eta: { key: WRITER_ETA_KEY, p80Minutes: 20 } }];
	(globalThis as any)[registry] = { live: () => forks, all: () => forks, waiting: () => [] };
	assert.equal(await work({ action: "list" }), "doing bug: fix it (eta ~12-20m ~1.2M)");
	await work({ action: "add", key: "other", text: "more" });
	expand();
	assert.match(lastWidget()!.join("\n"), /bug eta ~12-20m ~1\.2M/);
});

test("the work list shows the ETA of a persisted team member when it is the longest", async () => {
	writeTable(state);
	const file = path.join(state, "llm-prompts", "eta", "table.json");
	const table = JSON.parse(fs.readFileSync(file, "utf8"));
	table.rows['["role","reader"]'] = { runs: 9, at: { "0": { minutes: { p50: 30, p80: 50 }, turns: { p50: 5, p80: 9 }, tokens: { p50: 100_000, p80: 200_000 } } } };
	fs.writeFileSync(file, JSON.stringify(table));
	const { work } = await load();
	await work({ action: "add", key: "bug", text: "fix it", type: "fix" });
	const files = tempDir("work-eta-team");
	const member = { id: "m1", name: "m", task: "t", work: "bug", role: "reader", state: "running", startedAt: Date.now(), turnsUsed: 0, eta: { key: { ...WRITER_ETA_KEY, role: "reader" }, p80Minutes: 50 } };
	fs.writeFileSync(path.join(files, "members.json"), JSON.stringify([member]));
	const forks = [
		{ id: "w1", name: "w", task: "t", work: "bug", state: "running", startedAt: Date.now(), turnsUsed: 0, eta: { key: WRITER_ETA_KEY, p80Minutes: 20 } },
		{ id: "t1", name: "t", task: "t", work: "bug", role: "team", files, state: "running", startedAt: Date.now() },
	];
	(globalThis as any)[registry] = { live: () => forks, all: () => forks, waiting: () => [] };
	assert.equal(await work({ action: "list" }), "doing bug: fix it (eta ~30-50m ~100k)");
});

test("the work tool keeps the type of an ask", async () => {
	const { work, ctx } = await load();
	await work({ action: "add", key: "bug", text: "fix it", type: "fix" });
	const { sessionWork } = await import("../../../src/llm_prompts/prompts/pi/extensions/work.ts");
	assert.equal(sessionWork(ctx).find((row) => row.key === "bug")?.type, "fix");
});
