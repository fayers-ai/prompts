import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { collapsedMeta, WORK_COLLAPSE_SHORTCUT } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/view/collapse.ts";
import { useEnv } from "../helpers.ts";
import { load } from "./helpers.ts";

/** Keys that pi's defaults, this repo's other extensions and installed third-party extensions bind. */
const KNOWN_BINDINGS = [
	...["ctrl+shift+d", "ctrl+shift+f", "ctrl+shift+g", "ctrl+shift+o", "ctrl+shift+p", "ctrl+shift+up", "ctrl+shift+down"],
	...["ctrl+shift+a", "ctrl+shift+b", "ctrl+shift+y"],
	...["ctrl+shift+s", "ctrl+shift+w", "alt+o", "ctrl+g", "ctrl+'"],
];

describe("work widget collapse", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("the widget shows one summary line until ctrl+shift+l expands it", async () => {
		const { work, lastWidget, expand } = await load();
		for (const key of ["a", "b", "c"]) await work({ action: "add", key, text: key });
		assert.deepEqual(lastWidget(), ["Work \u00b7 2/2 \u00b7 1 queued \u00b7 ctrl+shift+l expands"]);
		await expand();
		assert.deepEqual(lastWidget(), ["Work \u00b7 2/2", " doing   a \u00b7 b", " queued  c"]);
		await expand();
		assert.equal(lastWidget()!.length, 1);
	});

	test("the work key is free of every known binding", () => {
		assert.ok(!KNOWN_BINDINGS.includes(WORK_COLLAPSE_SHORTCUT), `${WORK_COLLAPSE_SHORTCUT} is already bound`);
	});

	test("the collapsed line names the asks with failed CI", () => {
		const row = (key: string, state?: string) => ({ key, text: key, status: "doing", at: 0, links: state ? [{ ref: "o/r#1", kind: "pr", state }] : [] }) as any;
		assert.equal(collapsedMeta([row("a", "ci-failed"), row("b", "ci-pass")], "2/2"), "2/2 \u00b7 ci failed: a \u00b7 ctrl+shift+l expands");
	});
});
