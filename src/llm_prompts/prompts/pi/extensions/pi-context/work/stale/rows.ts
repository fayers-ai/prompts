import type { WorkRow } from "../store.ts";

const IDLE_WAITING_MS = 24 * 60 * 60 * 1000;

/** Why `row` repeats an earlier open ask that links one of the same issues, naming that ask. */
export function duplicateOf(rows: WorkRow[], row: WorkRow): string | undefined {
	if (row.status === "done") return undefined;
	for (const link of row.links ?? []) {
		if (link.kind !== "issue") continue;
		const first = rows.find((other) => other.status !== "done" && (other.links ?? []).some((candidate) => candidate.kind === "issue" && candidate.ref === link.ref));
		if (first && first.key !== row.key) return `${first.key} already links ${link.ref}: drop or merge this ask`;
	}
	return undefined;
}

/** Why a waiting ask with no link and no fork is stale once it has waited a day. */
export const idleWaiting = (row: WorkRow, hasForks: boolean): string | undefined =>
	row.status === "waiting" && !hasForks && !row.links?.length && Date.now() - row.at > IDLE_WAITING_MS ? "waiting a day with no link and no fork: finish, link or drop it" : undefined;
