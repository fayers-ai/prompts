import assert from "node:assert/strict";
import { test } from "vitest";
import { isStepRecipe } from "../../../src/llm_prompts/prompts/pi/extensions/spawn-recipe-warn/recipe.js";
import { loadExtension } from "../helpers.ts";

const steps = "Fix it.\n1. Open the file\n2. Change the flag\n3. Run the tests";
const refs = "Edit src/a.py:12 and src/b.ts:40 to match.";

test("flags numbered steps, file:line lists and per-fix test lists", () => {
	assert.equal(isStepRecipe(steps), true);
	assert.equal(isStepRecipe("Step 1: read. Step 2: edit."), true);
	assert.equal(isStepRecipe(refs), true);
	assert.equal(isStepRecipe(refs, { fresh: false }), false);
	assert.equal(isStepRecipe("Tests per fix:\n- fix A: test_a\n- fix B: test_b"), true);
});

test("leaves a goal-style prompt alone", () => {
	assert.equal(isStepRecipe("Goal: make the lint pass. Constraints: no new deps. Report the PR."), false);
	assert.equal(isStepRecipe("1. only one item\nSee src/a.py:12"), false);
	assert.equal(isStepRecipe("Read the issue first, then report."), false);
	assert.equal(isStepRecipe("Constraints:\n1. No new deps\n2. Keep the API\n3. Report the PR"), false);
	assert.equal(isStepRecipe("Findings:\n1. src/a.py:12 leaks\n2. src/b.ts:40 is dead", { fresh: false }), false);
	assert.equal(isStepRecipe(""), false);
	assert.equal(isStepRecipe(undefined), false);
});

const ext = await loadExtension("spawn-recipe-warn/index");
const result = (text = "started") => ({ content: [{ type: "text", text }] });

test("appends a warning to a fork result and never blocks", async () => {
	for (const [toolName, input] of [["fork", { task: steps }], ["fork_steer", { message: steps }], ["fork_resume", { task: steps }]] as const) {
		const out = await ext.fire("tool_result", { toolName, input, ...result() });
		assert.equal(out.content.length, 2);
		assert.match(out.content[1].text, /goal/);
		assert.equal(out.isError, undefined);
	}
});

test("a file:line list sent to fork_steer or fork_resume is not a recipe", async () => {
	for (const [toolName, input] of [["fork_steer", { message: refs }], ["fork_resume", { task: refs }]] as const) {
		assert.equal(await ext.fire("tool_result", { toolName, input, ...result() }), undefined);
	}
	const out = await ext.fire("tool_result", { toolName: "fork", input: { task: refs }, ...result() });
	assert.equal(out.content.length, 2);
});

test("a goal-style fork and other tools are left alone", async () => {
	assert.equal(await ext.fire("tool_result", { toolName: "fork", input: { task: "Goal: fix it." }, ...result() }), undefined);
	assert.equal(await ext.fire("tool_result", { toolName: "bash", input: { task: steps }, ...result() }), undefined);
	assert.equal(await ext.fire("tool_call", { toolName: "fork", input: { task: steps } }), undefined);
});
