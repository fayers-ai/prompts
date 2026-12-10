import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { tempDir, useEnv } from "../../helpers.ts";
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
	assert.equal(note, "The task names files within 10 lines of their file-length limit or over it: over.py (120/100), src/near.ts (95/100). The file-length check fails a new file over its limit. An existing file may grow up to 10% over its limit. Test files are exempt. Consider splitting a long file into several files, or making a new module folder for them.\n");
	assert.equal(longFilesNote(repo, "Fix src/short.ts.", 100, undefined, 110), "");
	assert.equal(longFilesNote(repo, "Fix over.py.", undefined), "");
	fs.mkdirSync(path.join(repo, "tests"));
	for (const name of ["tests/long.py", "b.test.ts"]) fs.writeFileSync(path.join(repo, name), "x\n".repeat(120));
	execFileSync("git", ["add", "tests/long.py", "b.test.ts"], { cwd: repo });
	assert.equal(longFilesNote(repo, "Fix tests/long.py and b.test.ts.", 100, String.raw`(^|/)tests/|\.test\.ts$`, 110), "");
});

describe("with the installed per-directory limits", () => {
	const agentDir = tempDir("long-files-agent");
	useEnv({ PI_CODING_AGENT_DIR: agentDir });

	test("checks each file against the maxFileLines of the longest projects key holding it", () => {
		const repo = fs.realpathSync(tempDir("long-files-projects"));
		fs.mkdirSync(path.join(repo, "strict"));
		for (const name of ["loose.ts", "strict/tight.ts"]) fs.writeFileSync(path.join(repo, name), "x\n".repeat(50));
		execFileSync("git", ["init", "-q"], { cwd: repo });
		execFileSync("git", ["add", "."], { cwd: repo });
		fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
		fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxFileLines: 400, maxGrownFileLines: 440, projects: { [path.join(repo, "strict")]: { maxFileLines: 55, maxGrownFileLines: 60 } } }));
		assert.equal(longFilesNote(repo, "Fix loose.ts and strict/tight.ts."), "The task names files within 10 lines of their file-length limit or over it: strict/tight.ts (50/55). The file-length check fails a new file over its limit. An existing file may grow up to 9% over its limit. Test files are exempt. Consider splitting a long file into several files, or making a new module folder for them.\n");
	});
});
