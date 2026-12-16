import "../helpers.ts";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "vitest";

const EXTENSIONS = "src/llm_prompts/prompts/pi/extensions";
const PI_SLASH_COMMANDS = "node_modules/@earendil-works/pi-coding-agent/dist/core/slash-commands.js";

function sources(dir: string): string[] {
	return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
		const path = join(dir, entry.name);
		return entry.isDirectory() ? sources(path) : path.endsWith(".ts") ? [path] : [];
	});
}

test("no shipped pi extension registers a command named like a pi built-in command", () => {
	const builtins = new Set([...readFileSync(PI_SLASH_COMMANDS, "utf8").matchAll(/\{ name: "([^"]+)"/g)].map((m) => m[1]));
	assert.ok(builtins.has("resume"), "built-in command list not read");
	const clashes = sources(EXTENSIONS).flatMap((file) =>
		[...readFileSync(file, "utf8").matchAll(/registerCommand\(\s*"([^"]+)"/g)].filter((m) => builtins.has(m[1])).map((m) => `${file}: /${m[1]}`),
	);
	assert.deepEqual(clashes, []);
});
