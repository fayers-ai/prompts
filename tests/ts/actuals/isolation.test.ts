import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

const root = path.join(import.meta.dirname);
const files = (dir: string): string[] => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? (e.name === "fixtures" || e.name === "node_modules" ? [] : files(path.join(dir, e.name))) : e.name.endsWith(".ts") ? [path.join(dir, e.name)] : []));

test("a test file that can write ETA actuals imports helpers.ts or clean-env.ts", () => {
	const bad = files(root).filter((file) => {
		const text = fs.readFileSync(file, "utf8");
		const imports = text.split("\n").filter((line) => line.startsWith("import "));
		return imports.some((line) => /\/(pi-context\/background|pi-context\/registry|pi-context\/eta\/actuals)\.ts"/.test(line)) && !imports.some((line) => /\/(helpers|clean-env)\.ts"/.test(line));
	});
	assert.deepEqual(bad.map((file) => path.relative(root, file)), []);
});
