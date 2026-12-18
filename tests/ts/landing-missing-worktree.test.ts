import assert from "node:assert/strict";
import { test } from "vitest";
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

test("a fork whose local branch is gone escalates with nothing unpushed instead of throwing", async () => {
	const landing = makeLanding({
		git: async (_cwd: string, args: string[]) => (args[0] === "rev-parse" && args.includes("refs/heads/b")) || args[0] === "rev-list" ? { code: 128, out: "fatal: bad revision" } : { code: 0, out: "" },
		exists: async () => false,
		homedir: "/home/u",
		removeProvided: async () => ({ code: 0, out: "" }),
	});
	const tree = { path: "/wt/gone", repo: "/repo", branch: "b", base: "main" } as never;
	const result = await landing.landNow({ tree, first: { type: "fork-failed", reason: "x" } } as never);
	assert.equal(result.state, "escalated");
	assert.equal((result as { unpushed?: { count: number } }).unpushed?.count, 0);
});
