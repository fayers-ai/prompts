import fs from "node:fs";
import path from "node:path";
import { pidAlive } from "../../registry.ts";
import { askFileNames } from "../discover/dedupe.ts";
import { withLockSync } from "../fork/lock.ts";
import type { Link } from "../links.ts";
import { readFile, type WorkRow } from "../store.ts";

/** Marks the error `claimIssue` throws where another live session holds an issue. */
class ClaimRefusal extends Error {}

/** True for the error `claimIssue` throws where another live session holds an issue. */
export function isClaimRefusal(error: unknown): error is Error {
	return error instanceof ClaimRefusal;
}

/** Every per-checkout ask directory under the work store `root`. */
function repoDirs(root: string): string[] {
	try {
		return fs.readdirSync(root, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => path.join(root, entry.name));
	} catch {
		return [];
	}
}

/** True for an ask being worked, which holds the issues it links. A queued ask holds none. */
export const holdsIssues = (row: WorkRow) => row.status === "doing" || row.status === "waiting";

/** The error naming the other live session whose doing or waiting ask links the issue `link`, or undefined. `file` is the ask file of the caller, which never holds itself. */
function holderOf(file: string, link: Link): string | undefined {
	const root = path.dirname(path.dirname(file));
	for (const dir of repoDirs(root)) for (const name of askFileNames(dir)) {
		const other = path.join(dir, name);
		if (other === file) continue;
		const { pid, rows } = readFile(other);
		const row = pid && pid !== process.pid && pidAlive(pid) ? rows.find((candidate) => holdsIssues(candidate) && candidate.links?.some((own) => own.kind === "issue" && own.ref === link.ref)) : undefined;
		if (row) return `${link.ref} is already held by session ${name.slice(0, -".json".length)}, ask ${row.key}. Pick another issue`;
	}
	return undefined;
}

/** Runs `record`, which saves new links, unless another live session's doing or waiting ask links one of the issues among `links` already, then throws. The check and `record` run under one lock on the work store root, so it spans every checkout and repo. With no issue among `links`, `record` runs at once. */
export function claimIssue<T>(file: string, links: Link | Link[], record: () => T): T {
	const issues = [links].flat().filter((link) => link.kind === "issue");
	if (!issues.length) return record();
	return withLockSync(path.join(path.dirname(path.dirname(file)), "claims"), () => {
		for (const link of issues) {
			const held = holderOf(file, link);
			if (held) throw new ClaimRefusal(held);
		}
		return record();
	});
}
