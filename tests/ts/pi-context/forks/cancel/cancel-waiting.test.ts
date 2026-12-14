import "../../../helpers.ts";
import assert from "node:assert/strict";
import { beforeEach, describe, test } from "node:test";
import { registryOf } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { eventually, resetForks, start } from "../../../fork-harness.ts";

describe("fork_cancel on a cold worker waiting for its stub", () => {
	beforeEach(resetForks);

	test("drops the worker so it never starts", async () => {
		const { tools, ctx, sent, launch } = await start({ task: "STUB_REPORT", name: "lead", model: "prov/cheap" });
		assert.match((await launch({ task: "STUB_REPORT", name: "waiter", model: "prov/cheap" })).content[0].text, /waiter starts when stub-/);
		assert.match((await tools.fork_cancel.execute("c", { name: "waiter" }, undefined, undefined, ctx)).content[0].text, /^cancelled fork waiter/);
		await eventually(() => registryOf().all().find((run) => run.name === "lead")?.state === "done");
		await new Promise((resolve) => setTimeout(resolve, 300));
		assert.equal(registryOf().all().some((run) => run.name === "waiter"), false);
		assert.equal(sent.some(([message]) => /fork waiter/.test((message as { content: string }).content)), false);
	});
});
