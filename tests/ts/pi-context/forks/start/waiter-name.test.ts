import "../../../helpers.ts";
import assert from "node:assert/strict";
import { beforeEach, describe, test } from "vitest";
import { eventually, resetForks, start } from "../../../fork-harness.ts";
import { registryOf } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

describe("fork with the name of a cold worker waiting for its stub", () => {
	beforeEach(resetForks);

	test("refuses, naming the stub, so the waiter and a second copy never share a worktree", async () => {
		const { tools, ctx, launch } = await start({ task: "STUB_REPORT", name: "lead", model: "prov/cheap" });
		assert.match((await launch({ task: "STUB_REPORT", name: "waiter", model: "prov/cheap" })).content[0].text, /waiter starts when stub-/);
		await assert.rejects(launch({ task: "STUB_REPORT", name: "waiter", model: "prov/cheap" }), /fork waiter waits for stub-\w+ to start/);
		await assert.rejects(tools.fork.execute("w", { task: "x", name: "waiter" }, undefined, undefined, ctx), /fork waiter waits for stub-/);
		await eventually(() => registryOf().all().find((run) => run.name === "lead")?.state === "done");
	});

	test("refuses a repeat of a live fork's call with the same name and task, but not a different task", async () => {
		const { launch } = await start({ task: "STUB_REPORT", name: "lead", model: "prov/cheap" });
		await assert.rejects(launch({ task: "STUB_REPORT", name: "lead", model: "prov/cheap" }), /fork lead is already running this task\. Wait for its result, or run fork_steer on it/);
		assert.match((await launch({ task: "OTHER_TASK", name: "lead", model: "prov/cheap" })).content[0].text, /lead/);
		await eventually(() => registryOf().all().find((run) => run.name === "lead")?.state === "done");
	});
});
