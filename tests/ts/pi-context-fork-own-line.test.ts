import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { worktreeLine } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import type { Worktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";

const tree = (base: string): Worktree => ({ repo: "/r", path: "/w", branch: "feature/x", base, snapshot: "s", own: true });

describe("worktreeLine for a writer with its own branch", () => {
	test("calls a base without the push remote prefix a local branch, names the push remote, and names the contribute command", () => {
		assert.match(worktreeLine(tree("fork/name")), /Your branch is feature\/x, from the local branch fork\/name\. Push it to origin: in a contribute repo, open the PR with `llm-prompts contribute open`\./);
	});

	test("leaves a base on the push remote as it is", () => {
		assert.match(worktreeLine(tree("origin/main")), /from origin\/main\. Push it to origin/);
	});
});
