import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { installedValue } from "../installed.ts";

/** How many lines under the file-length limit a file counts as near it. */
const NEAR_LINES = 10;
const SOURCE_NAME = /[\w./-]+\.(?:py|[cm]?[jt]sx?)\b/g;

/** The lines in `file`, counting an unterminated last line, or 0 when it cannot be read. */
function lineCount(file: string): number {
	try {
		const text = fs.readFileSync(file, "utf8");
		return text.split("\n").length - (text.endsWith("\n") || !text ? 1 : 0);
	} catch {
		return 0;
	}
}

/** A line naming each tracked source file that `task` names, by path or file name, that is within NEAR_LINES of its file-length limit or over it, since the file-length check fails a new file over its limit and a change that grows an existing file past its grown limit. It skips test files, which match `testPath`. The limits are `limit` and `grownLimit` when given, else `maxFileLines` and `maxGrownFileLines` of the installed `forks.json` for that file, and a file without both is left out. */
export function longFilesNote(dir: string, task: string, limit?: number, testPath = installedValue("testPath"), grownLimit?: number): string {
	const named = new Set(task.match(SOURCE_NAME));
	if (!named.size) return "";
	let tracked: string[];
	try {
		tracked = execFileSync("git", ["ls-files"], { cwd: dir, encoding: "utf8" }).split("\n");
	} catch {
		return "";
	}
	const long = tracked
		.filter((file) => (named.has(file) || named.has(path.basename(file))) && !(typeof testPath === "string" && new RegExp(testPath).test(file)))
		.map((file) => [file, lineCount(path.join(dir, file)), limit ?? installedValue("maxFileLines", undefined, path.join(dir, file)), grownLimit ?? installedValue("maxGrownFileLines", undefined, path.join(dir, file))] as const)
		.filter((entry): entry is readonly [string, number, number, number] => typeof entry[2] === "number" && typeof entry[3] === "number" && entry[1] >= entry[2] - NEAR_LINES);
	if (!long.length) return "";
	const [, , max, grown] = long[0];
	return `The task names files within ${NEAR_LINES} lines of their file-length limit or over it: ${long.map(([file, lines, fileMax]) => `${file} (${lines}/${fileMax})`).join(", ")}. The file-length check fails a new file over its limit. An existing file may grow up to ${Math.round((grown / max - 1) * 100)}% over its limit. Test files are exempt. Consider splitting a long file into several files, or making a new module folder for them.\n`;
}
