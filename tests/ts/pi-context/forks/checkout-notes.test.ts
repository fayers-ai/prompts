import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { tempDir } from "../../helpers.ts";
import { checkoutNotes } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/dir/notes.ts";

test("names the git checkout inside a worktree root that is not one, and checks its packages there", () => {
	const root = tempDir("tree-root");
	const checkout = path.join(root, "src", "Pkg");
	fs.mkdirSync(checkout, { recursive: true });
	fs.writeFileSync(path.join(checkout, "package-lock.json"), "{}");
	assert.equal(checkoutNotes({ path: root, checkout }, ""), `Your git checkout: ${checkout}. Run git commands there.\nIts node_modules is not installed: run \`npm ci\` before you run tests.\n`);
	assert.equal(checkoutNotes({ path: checkout, checkout }, ""), "Its node_modules is not installed: run `npm ci` before you run tests.\n");
	assert.equal(checkoutNotes({ path: root }, ""), "");
});
