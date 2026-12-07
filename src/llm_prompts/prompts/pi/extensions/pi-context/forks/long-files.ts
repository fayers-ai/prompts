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

/** A line naming each tracked source file that `task` names, by path or file name, that is within NEAR_LINES of `limit` or over it, since the file-length check fails a new file over `limit` and a change that grows an existing file past `grownLimit`. It skips test files, which match `testPath`. `limit`, `testPath` and `grownLimit` default to `maxFileLines`, `testPath` and `maxGrownFileLines` of the installed `forks.json`, and without both limits the line is empty. */
export function longFilesNote(dir: string, task: string, limit = installedValue("maxFileLines"), testPath = installedValue("testPath"), grownLimit = installedValue("maxGrownFileLines")): string {
	const named = new Set(task.match(SOURCE_NAME));
	if (typeof limit !== "number" || typeof grownLimit !== "number" || !named.size) return "";
	let tracked: string[];
	try {
		tracked = execFileSync("git", ["ls-files"], { cwd: dir, encoding: "utf8" }).split("\n");
	} catch {
		return "";
	}
	const long = tracked
		.filter((file) => (named.has(file) || named.has(path.basename(file))) && !(typeof testPath === "string" && new RegExp(testPath).test(file)))
		.map((file) => [file, lineCount(path.join(dir, file))] as const)
		.filter(([, lines]) => lines >= limit - NEAR_LINES);
	return long.length ? `The task names files within ${NEAR_LINES} lines of the ${limit}-line file-length limit or over it: ${long.map(([file, lines]) => `${file} (${lines})`).join(", ")}. The file-length check fails a new file over ${limit} lines. An existing file may grow up to ${Math.round((grownLimit / limit - 1) * 100)}% over the limit, to ${grownLimit} lines. Test files are exempt.\n` : "";
}
