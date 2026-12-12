import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { removeScratchTmp, useScratchTmp } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/tmp/scratch.ts";

test("a child that inherits its parent's scratch TMPDIR makes a sibling dir, not a nested one", () => {
	const root = mkdtempSync(join(tmpdir(), "scratch-root-"));
	const parent = join(root, "pi-tmp-parent");
	mkdirSync(parent);
	const child = useScratchTmp({ TMPDIR: parent });
	assert.equal(dirname(child), root);
	rmSync(root, { recursive: true, force: true });
});

test("a reload keeps the scratch dir and the next instance reuses it", () => {
	const root = mkdtempSync(join(tmpdir(), "scratch-root-"));
	const first = useScratchTmp({ TMPDIR: root });
	writeFileSync(join(first, "reply.txt"), "x");
	removeScratchTmp(first, "reload");
	assert.ok(existsSync(join(first, "reply.txt")));
	const env: NodeJS.ProcessEnv = { TMPDIR: root };
	assert.equal(useScratchTmp(env), first);
	assert.equal(env.TMPDIR, first);
	removeScratchTmp(first, "quit");
	assert.ok(!existsSync(first));
	rmSync(root, { recursive: true, force: true });
});
