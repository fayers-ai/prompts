import fs from "node:fs";
import path from "node:path";
import { readFile, repoDir, type WorkRow } from "../store.ts";

/** The names of the ask files in `dir`. */
export function askFileNames(dir: string): string[] {
	try {
		return fs.readdirSync(dir).filter((name) => name.endsWith(".json"));
	} catch {
		return [];
	}
}

/** The open ask of any session in this repo that links `ref` (`owner/repo#N`), or undefined. A done ask does not count. */
export function openAskFor(cwd: string, ref: string): WorkRow | undefined {
	const dir = repoDir(cwd);
	for (const name of askFileNames(dir)) {
		const row = readFile(path.join(dir, name)).rows.find((candidate) => candidate.status !== "done" && candidate.links?.some((link) => link.ref === ref));
		if (row) return row;
	}
	return undefined;
}
