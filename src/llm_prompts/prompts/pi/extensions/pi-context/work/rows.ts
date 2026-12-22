import { forkRegistry } from "../registry.ts";
import { awaitsApproval } from "./links.ts";
import { STATUSES, type Status, type WorkRow } from "./store.ts";

export type Fork = { name: string; task: string; work?: string; endedAt?: number };
const mentions = (fork: Fork, key: string) => new RegExp(`(?<![\\w.-])${key.replace(/[.]/g, "\\.")}(?![\\w-]|\\.\\w)`).test(fork.task);

/** The forks working an ask: one whose work names it. A fork without work counts when it is named after the ask, or its task names the ask while no ask bears the fork's name. */
export const ownForks = <T extends Fork>(row: WorkRow, rows: WorkRow[], forks: T[]): T[] =>
	forks.filter((fork) => (fork.work ? fork.work === row.key : fork.name === row.key || (!rows.some((other) => other.key === fork.name) && mentions(fork, row.key))));

/** The one open ask a fork works, or undefined when it works none or several. */
export const askOf = (rows: WorkRow[], fork: Fork) => {
	const keys = rows.filter((row) => row.status !== "done" && ownForks(row, rows, [fork]).length).map((row) => row.key);
	return keys.length === 1 ? keys[0] : undefined;
};

export const keysOf = (rows: WorkRow[], status: Status) => rows.filter((row) => row.status === status).map((row) => row.key);
/** Whether a running or queued fork works the ask. */
export const forked = (row: WorkRow, rows: WorkRow[]) => ownForks(row, rows, [...(forkRegistry()?.live() ?? []), ...(forkRegistry()?.waiting?.() ?? [])]).length > 0;
/** The asks that count toward the cap: the doing ones and the waiting ones a fork still works, but no close-out ask. */
export const counted = (rows: WorkRow[]) => rows.filter((row) => !row.closeout && (row.status === "doing" || (row.status === "waiting" && forked(row, rows)))).map((row) => row.key);
export const active = (rows: WorkRow[]) => counted(rows).length;

/** The status an ask shows: `approval` for a waiting one with a linked PR that waits on the user's approval, else its status. */
export const shownStatus = (row: WorkRow) => (row.closeout && row.status === "doing" ? "closing" : row.status === "waiting" && awaitsApproval(row.links) ? "approval" : row.status);

/** The asks grouped by the status they show, leaving out empty groups. */
export const workGroups = (rows: WorkRow[]) =>
	(["doing", "closing", ...STATUSES.slice(1), "approval"] as const).map((status) => [status, rows.filter((row) => shownStatus(row) === status).map((row) => row.key)] as const).filter(([, keys]) => keys.length);
