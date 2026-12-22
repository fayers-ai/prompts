import { openAskFor } from "./dedupe.ts";
import { discover } from "./poll.ts";
import { dropped, readSkip } from "./skip.ts";
import { maxDiscovered } from "../../forks/settings.ts";
import { originRepo } from "../issue-note.ts";
import { withLockSync } from "../fork/lock.ts";
import { readFile, writeFile, type WorkRow } from "../store.ts";

/** Rows to add for each found PR that no open ask links, waiting on the PR so they take no slot, and for the best found issues, queued, so that at most `max` discovered issue asks are queued. */
export async function discoveredRows(cwd: string, have: WorkRow[], signal?: AbortSignal, now = Date.now(), skip: ReadonlySet<string> = new Set(), max = maxDiscovered()): Promise<WorkRow[]> {
	const rows: WorkRow[] = [];
	const repo = originRepo(cwd);
	if (!repo) return rows;
	const found = await discover(signal);
	const gone = readSkip(cwd);
	for (const pr of found.prs) {
		if (pr.repo.toLowerCase() !== repo.toLowerCase()) continue;
		const ref = `${pr.repo}#${pr.number}`;
		const key = `pr-${pr.repo.split("/").pop()}-${pr.number}`;
		if (openAskFor(cwd, ref) || have.some((row) => row.key === key) || skip.has(key) || dropped(gone, ref, pr.updatedAt)) continue;
		rows.push({ key, text: pr.title, status: "waiting", on: "pr", at: now, discovered: true, links: [{ ref, kind: "pr" }] });
	}
	let room = max - have.filter((row) => row.discovered && row.status === "queued" && row.key.startsWith("issue-")).length;
	for (const issue of found.issues) {
		if (room <= 0) break;
		if (issue.repo.toLowerCase() !== repo.toLowerCase()) continue;
		const ref = `${issue.repo}#${issue.number}`;
		const key = `issue-${issue.repo.split("/").pop()}-${issue.number}`;
		if (openAskFor(cwd, ref) || have.some((row) => row.key === key) || skip.has(key) || dropped(gone, ref, issue.updatedAt)) continue;
		rows.push({ key, text: issue.title, status: "queued", at: now, discovered: true, links: [{ ref, kind: "issue" }] });
		room--;
	}
	return rows;
}

/** Adds an ask to the session file `file` for each discovered PR (waiting) and issue (queued) of the repo of `cwd` that no open ask links, whose key is not in `skip` and that was not dropped since its last update. Returns whether it added any. */
export async function addDiscovered(cwd: string, file: string, signal?: AbortSignal, skip?: ReadonlySet<string>, max?: number): Promise<boolean> {
	const added = await discoveredRows(cwd, readFile(file).rows, signal, Date.now(), skip, max);
	if (!added.length) return false;
	withLockSync(file, () => {
		const { rows } = readFile(file);
		const fresh = added.filter((row) => !rows.some((have) => have.key === row.key));
		if (fresh.length) writeFile(file, [...rows, ...fresh]);
	});
	return true;
}
