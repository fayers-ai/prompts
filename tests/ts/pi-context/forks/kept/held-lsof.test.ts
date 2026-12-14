import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, test } from "node:test";
import { inUse } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/kept/held.ts";

// A platform without /proc, such as macOS, lists process working directories through lsof.
describe("a kept worktree held by a process on a platform without /proc", () => {
	let scratch: string;
	let oldPath: string | undefined;
	beforeEach(() => {
		scratch = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "held-lsof-")));
		oldPath = process.env.PATH;
	});
	afterEach(() => {
		process.env.PATH = oldPath;
		fs.rmSync(scratch, { recursive: true });
	});

	const fakeLsof = (...dirs: string[]) => {
		const bin = path.join(scratch, "bin");
		fs.mkdirSync(bin);
		fs.writeFileSync(path.join(bin, "lsof"), `#!/bin/sh\nprintf 'p1\\nfcwd\\n${dirs.map((dir) => `n${dir}\\n`).join("")}'\n`, { mode: 0o755 });
		process.env.PATH = `${bin}${path.delimiter}${oldPath}`;
	};

	test("is in use when lsof lists a process in it", () => {
		const tree = path.join(scratch, "tree");
		fs.mkdirSync(path.join(tree, "sub"), { recursive: true });
		fakeLsof("/elsewhere", path.join(tree, "sub"));
		assert.equal(inUse(tree, path.join(scratch, "no-proc")), true);
	});

	test("is not in use when lsof lists no process in it", () => {
		const tree = path.join(scratch, "tree");
		fs.mkdirSync(tree);
		fakeLsof("/elsewhere");
		assert.equal(inUse(tree, path.join(scratch, "no-proc")), false);
	});
});
