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
export const active = (rows: WorkRow[]) => keysOf(rows, "doing").length;

/** The asks grouped by status, leaving out empty groups. */
export const workGroups = (rows: WorkRow[]) => STATUSES.map((status) => [status, keysOf(rows, status)] as const).filter(([, keys]) => keys.length);
