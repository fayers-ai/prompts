import assert from "node:assert/strict";
import { test } from "node:test";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import { ghostPath } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/ghost/store.ts";

test("ghosts live under PI_CONTEXT_STATE_DIR when set, else in the agent directory", () => {
	const saved = process.env.PI_CONTEXT_STATE_DIR;
	try {
		delete process.env.PI_CONTEXT_STATE_DIR;
		assert.equal(ghostPath("k", "n"), `${getAgentDir()}/ghosts/k/n.json`);
		process.env.PI_CONTEXT_STATE_DIR = "/tmp/own-state";
		assert.equal(ghostPath("k", "n"), "/tmp/own-state/ghosts/k/n.json");
	} finally {
		if (saved === undefined) delete process.env.PI_CONTEXT_STATE_DIR; else process.env.PI_CONTEXT_STATE_DIR = saved;
	}
});
