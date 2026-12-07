import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { tempDir } from "../../helpers.ts";
import { longFilesNote } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/long-files.ts";

test("names each tracked source file the task names that is near or over the file-length limit", () => {
	const repo = tempDir("long-files");
	fs.mkdirSync(path.join(repo, "src"));
	for (const [name, lines] of [["src/short.ts", 80], ["over.py", 120], ["notes.md", 200], ["moved.ts", 1]] as const) fs.writeFileSync(path.join(repo, name), "x\n".repeat(lines));
	fs.writeFileSync(path.join(repo, "src/near.ts"), `${"x\n".repeat(94)}x`);
	execFileSync("git", ["init", "-q"], { cwd: repo });
	execFileSync("git", ["add", "."], { cwd: repo });
	fs.rmSync(path.join(repo, "moved.ts"));
	fs.mkdirSync(path.join(repo, "moved.ts"));
	const note = longFilesNote(repo, "Fix near.ts:12, src/short.ts, moved.ts and over.py, see notes.md and gone.ts.", 100, undefined, 110);
	assert.equal(note, "The task names files within 10 lines of the 100-line file-length limit or over it: over.py (120), src/near.ts (95). The file-length check fails a new file over 100 lines. An existing file may grow up to 10% over the limit, to 110 lines. Test files are exempt.\n");
	assert.equal(longFilesNote(repo, "Fix src/short.ts.", 100, undefined, 110), "");
	assert.equal(longFilesNote(repo, "Fix over.py.", undefined), "");
	fs.mkdirSync(path.join(repo, "tests"));
	for (const name of ["tests/long.py", "b.test.ts"]) fs.writeFileSync(path.join(repo, name), "x\n".repeat(120));
	execFileSync("git", ["add", "tests/long.py", "b.test.ts"], { cwd: repo });
	assert.equal(longFilesNote(repo, "Fix tests/long.py and b.test.ts.", 100, String.raw`(^|/)tests/|\.test\.ts$`, 110), "");
});
