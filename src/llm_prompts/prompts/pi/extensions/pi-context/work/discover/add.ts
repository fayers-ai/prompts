import { openAskFor } from "./dedupe.ts";
import { discoverPrs } from "./poll.ts";
import { originRepo } from "../issue-note.ts";
import { withLockSync } from "../fork/lock.ts";
import { readFile, writeFile, type WorkRow } from "../store.ts";

/** Rows to add for each found PR that no open ask links, waiting on the PR so they take no slot. */
export async function discoveredRows(cwd: string, have: WorkRow[], signal?: AbortSignal, now = Date.now(), skip: ReadonlySet<string> = new Set()): Promise<WorkRow[]> {
	const rows: WorkRow[] = [];
	const repo = originRepo(cwd);
	if (!repo) return rows;
	for (const pr of await discoverPrs(signal)) {
		if (pr.repo.toLowerCase() !== repo.toLowerCase()) continue;
		const ref = `${pr.repo}#${pr.number}`;
		const key = `pr-${pr.repo.split("/").pop()}-${pr.number}`;
		if (openAskFor(cwd, ref) || have.some((row) => row.key === key) || skip.has(key)) continue;
		rows.push({ key, text: pr.title, status: "waiting", on: "pr", at: now, discovered: true, links: [{ ref, kind: "pr" }] });
	}
	return rows;
}

/** Adds a waiting ask to the session file `file` for each open PR of the user in the repo of `cwd` that no open ask links and whose key is not in `skip`. Returns whether it added any. */
export async function addDiscovered(cwd: string, file: string, signal?: AbortSignal, skip?: ReadonlySet<string>): Promise<boolean> {
	const found = await discoveredRows(cwd, readFile(file).rows, signal, Date.now(), skip);
	if (!found.length) return false;
	withLockSync(file, () => {
		const { rows } = readFile(file);
		const fresh = found.filter((row) => !rows.some((have) => have.key === row.key));
		if (fresh.length) writeFile(file, [...rows, ...fresh]);
	});
	return true;
}
