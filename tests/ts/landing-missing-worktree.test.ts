import assert from "node:assert/strict";
import { test } from "node:test";
import { makeLanding } from "../../src/llm_prompts/prompts/pi/extensions/core/landing.js";

test("a writer's moved worktree is reported as missing, not as a spawn error", async () => {
	const landing = makeLanding({
		git: async () => ({ code: 1, out: "spawn git ENOENT" }),
		exists: async () => false,
		homedir: "/home/u",
		removeProvided: async () => ({ code: 0, out: "" }),
	});
	const tree = { path: "/wt/gone", repo: "/repo", branch: "b", base: "main" } as never;
	assert.match((await landing.refusal(tree)) ?? "", /worktree is missing: \/wt\/gone/);
});
