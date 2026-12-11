import assert from "node:assert/strict";
import { existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname } from "node:path";
import { test } from "node:test";
import { removeScratchTmp, useScratchTmp } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/scratch-tmp.ts";

test("each call gives its own TMPDIR under the system temp dir, and removal deletes it", () => {
	const env: NodeJS.ProcessEnv = { TMPDIR: tmpdir() };
	const first = useScratchTmp(env);
	assert.equal(env.TMPDIR, first);
	assert.equal(dirname(first), tmpdir());
	assert.ok(existsSync(first));
	const second = useScratchTmp({ TMPDIR: first });
	assert.notEqual(first, second);
	assert.equal(dirname(second), tmpdir(), "a fork's dir is not nested in its parent's");
	removeScratchTmp(first);
	removeScratchTmp(second);
	assert.ok(!existsSync(first) && !existsSync(second));
	rmSync(first, { recursive: true, force: true });
});
