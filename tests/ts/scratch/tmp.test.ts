import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { useScratchTmp } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/tmp/scratch.ts";

test("a child that inherits its parent's scratch TMPDIR makes a sibling dir, not a nested one", () => {
	const root = mkdtempSync(join(tmpdir(), "scratch-root-"));
	const parent = join(root, "pi-tmp-parent");
	mkdirSync(parent);
	const child = useScratchTmp({ TMPDIR: parent });
	assert.equal(dirname(child), root);
	rmSync(root, { recursive: true, force: true });
});
