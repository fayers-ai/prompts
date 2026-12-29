import fs from "node:fs";
import os from "node:os";
import path from "node:path";

/** The JSON object in `file`, or `{}` when it is missing or invalid. */
export function readJson(file: string): Record<string, unknown> {
	try { return JSON.parse(fs.readFileSync(file, "utf8")) as Record<string, unknown>; } catch { return {}; }
}

/** `target` with its symlinks resolved, or only made absolute when it does not exist. */
function realPath(target: string): string {
	try {
		return fs.realpathSync(target);
	} catch {
		return path.resolve(target);
	}
}

/** Whether `cwd` is `dir` or inside it, with a leading `~` in `dir` expanded and symlinks on both sides resolved. */
export function inside(cwd: string, dir: string): boolean {
	return !path.relative(realPath(dir.replace(/^~(?=$|\/)/, os.homedir())), realPath(cwd)).startsWith("..");
}
