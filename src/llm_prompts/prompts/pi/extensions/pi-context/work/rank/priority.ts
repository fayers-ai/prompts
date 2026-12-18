// Orders the queued asks of a session by the Priority score of their linked issues, read through `fai-prompts issue priority`.
import { runner } from "../proc/runner.ts";
import type { WorkRow } from "../store.ts";

const ISSUE_REF = /^[\w.-]+\/[\w.-]+#\d+$/;
const SCORE_TTL_MS = 5 * 60_000;
const MISS_TTL_MS = 60_000;
const READ_TIMEOUT_MS = 30_000;
const cache = new Map<string, { score: number | null; until: number }>();

/** Reads the scores of the issues `refs` that are not cached. A failed read leaves them unscored for a minute. */
async function readScores(refs: string[], cwd: string, now: number) {
	const stale = refs.filter((ref) => (cache.get(ref)?.until ?? 0) <= now);
	if (!stale.length) return;
	try {
		const { stdout } = await runner.execFile("fai-prompts", ["issue", "priority", ...stale], { cwd, timeout: READ_TIMEOUT_MS });
		const found = JSON.parse(stdout) as Record<string, number | null>;
		for (const ref of stale) cache.set(ref, { score: typeof found[ref] === "number" ? found[ref] : null, until: now + SCORE_TTL_MS });
	} catch {
		for (const ref of stale) cache.set(ref, { score: null, until: now + MISS_TTL_MS });
	}
}

const issueRefs = (row: WorkRow) => (row.links ?? []).filter((link) => link.kind === "issue" && ISSUE_REF.test(link.ref)).map((link) => link.ref);
const scoreOf = (row: WorkRow) => Math.max(-Infinity, ...issueRefs(row).map((ref) => cache.get(ref)?.score ?? -Infinity));

/**
 * Reorders the queued asks in `rows`, in the places the queued asks hold: asks moved by hand first, then those whose linked issue has a score, highest first, then the rest.
 * Each group keeps queue order among equals. Where no queued ask has a linked issue, or no score can be read, the order does not change.
 */
export async function rankQueue(rows: WorkRow[], cwd: string, now = Date.now()) {
	const queued = rows.filter((row) => row.status === "queued");
	const refs = queued.filter((row) => !row.moved).flatMap(issueRefs);
	if (queued.length < 2 || !refs.length) return;
	await readScores(refs, cwd, now);
	const group = (row: WorkRow) => (row.moved ? 0 : scoreOf(row) > -Infinity ? 1 : 2);
	const ranked = queued.map((row, index) => ({ row, index })).sort((a, b) => group(a.row) - group(b.row) || (group(a.row) === 1 ? scoreOf(b.row) - scoreOf(a.row) : 0) || a.index - b.index);
	const slots = rows.map((row, index) => (row.status === "queued" ? index : -1)).filter((index) => index >= 0);
	slots.forEach((slot, at) => { rows[slot] = ranked[at].row; });
}
