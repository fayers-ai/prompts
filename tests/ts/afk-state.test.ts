import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import path from "node:path";
import { tempDir } from "./helpers.ts";
import { afkActive, writeAfkState } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/afk-state.ts";
import { maxLive } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

test("a session's AFK state file raises the fork limit until it is cleared", () => {
	const dir = tempDir("afk");
	fs.mkdirSync(path.join(dir, "pi-context"));
	fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), '{"maxLive":4}');
	assert.equal(maxLive(dir), 4);
	writeAfkState(dir, "s1", true);
	assert.equal(afkActive(dir), true);
	assert.equal(maxLive(dir), 8);
	writeAfkState(dir, "s1", false);
	assert.equal(maxLive(dir), 4);
});
