import fs from "node:fs";
import path from "node:path";
import { readFile, repoDir, type WorkRow } from "../store.ts";

/** The open ask of any session in this repo that links `ref` (`owner/repo#N`), or undefined. A done ask does not count. */
export function openAskFor(cwd: string, ref: string): WorkRow | undefined {
	const dir = repoDir(cwd);
	let names: string[] = [];
	try {
		names = fs.readdirSync(dir).filter((name) => name.endsWith(".json"));
	} catch {}
	for (const name of names) {
		const row = readFile(path.join(dir, name)).rows.find((candidate) => candidate.status !== "done" && candidate.links?.some((link) => link.ref === ref));
		if (row) return row;
	}
	return undefined;
}
