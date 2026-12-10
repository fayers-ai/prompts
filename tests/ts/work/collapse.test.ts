import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { collapsedMeta } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/view/collapse.ts";
import { useEnv } from "../helpers.ts";
import { load } from "./helpers.ts";

describe("work widget collapse", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("the widget shows one summary line until ctrl+shift+w expands it", async () => {
		const { work, lastWidget, expand } = await load();
		for (const key of ["a", "b", "c"]) await work({ action: "add", key, text: key });
		assert.deepEqual(lastWidget(), ["Work \u00b7 2/2 \u00b7 1 queued \u00b7 ctrl+shift+w expands"]);
		await expand();
		assert.deepEqual(lastWidget(), ["Work \u00b7 2/2", " doing   a \u00b7 b", " queued  c"]);
		await expand();
		assert.equal(lastWidget()!.length, 1);
	});

	test("the collapsed line names the asks with failed CI", () => {
		const row = (key: string, state?: string) => ({ key, text: key, status: "doing", at: 0, links: state ? [{ ref: "o/r#1", kind: "pr", state }] : [] }) as any;
		assert.equal(collapsedMeta([row("a", "ci-failed"), row("b", "ci-pass")], "2/2"), "2/2 \u00b7 ci failed: a \u00b7 ctrl+shift+w expands");
	});
});
