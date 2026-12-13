import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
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
	assert.equal(await work({ action: "list" }), "doing bug: fix it (eta ~12m 40t 1.2M)");
	await work({ action: "add", key: "other", text: "more" });
	expand();
	assert.match(lastWidget()!.join("\n"), /bug eta ~12m 40t 1\.2M/);
});

test("the work tool keeps the type of an ask", async () => {
	const { work, ctx } = await load();
	await work({ action: "add", key: "bug", text: "fix it", type: "fix" });
	const { sessionWork } = await import("../../../src/llm_prompts/prompts/pi/extensions/work.ts");
	assert.equal(sessionWork(ctx).find((row) => row.key === "bug")?.type, "fix");
});
