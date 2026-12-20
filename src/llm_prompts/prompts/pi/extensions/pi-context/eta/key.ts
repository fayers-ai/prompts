// Resolves the task ETA key of a fork once at its start, and words its ETA for fork_list, the work list and /status.
// Config: `eta.branch_types` in config.toml (installed as `branchTypes`)
import type { Run } from "../registry.ts";
import { tokens } from "../live-view.ts";
import type { Actual } from "./actuals.ts";
import { lookupEta, type EtaTable } from "./table.ts";
import { ownForks } from "../work/rows.ts";
import type { WorkRow } from "../work/store.ts";

export const WORK_TYPES = ["fix", "feature", "refactor", "docs", "test", "review", "research", "design", "chore"] as const;

/** What a fork keeps from its start: its estimate key, the minutes the estimate gave as the median and as the 80th percentile, and the length of its task text. */
export type RunEta = { key: Actual["key"]; minutes?: number; p80Minutes?: number; chars?: number };

/** The type `branch` gives: the first segment that is a prefix of `branchTypes` or starts with it and a dash. */
const branchType = (branch: string | undefined, branchTypes: unknown): string | undefined => {
	const pairs = (Array.isArray(branchTypes) ? branchTypes : []).map((pair) => String(pair).split("="));
	for (const segment of (branch ?? "").split("/")) {
		const found = pairs.find(([prefix]) => prefix && (segment === prefix || segment.startsWith(`${prefix}-`)));
		if (found?.[1]) return found[1];
	}
	return undefined;
};

/** The key of `run`: the type of the ask it staffs, else the type its branch gives, else its agent or role. */
export function etaKeyOf(run: Pick<Run, "role" | "agent" | "model" | "own">, askType: string | undefined, branchTypes: unknown): Actual["key"] {
	const branch = branchType(run.own?.branch, branchTypes);
	const [type, typeSource] = askType ? [askType, "work" as const] : branch ? [branch, "branch" as const] : [run.agent ?? run.role, "role" as const];
	return { type, typeSource, role: run.role, agent: run.agent ?? null, model: run.model ?? null };
}

/** The key of `run` and the minutes the table gives for it at turn 0, as the median and the 80th percentile. */
export function startEta(run: Parameters<typeof etaKeyOf>[0], askType: string | undefined, branchTypes: unknown, table: EtaTable | undefined, task?: string): RunEta {
	const key = etaKeyOf(run, askType, branchTypes);
	const chars = task?.length;
	const left = table && lookupEta(table, key, 0, { chars });
	return { key, ...(left && { minutes: left.minutes.p50, p80Minutes: left.minutes.p80 }), ...(chars !== undefined && { chars }) };
}

const OVERDUE = "eta over p80";

const lookupAt = (table: EtaTable, eta: RunEta | undefined, turns: number, elapsedMs: number) => eta && lookupEta(table, eta.key, turns, { chars: eta.chars, elapsedMinutes: elapsedMs / 60_000 });

/** Whether the fork has run past the p80 minutes of its start estimate and no elapsed-time data of the table says how much is left. */
export function isOverdue(table: EtaTable | undefined, eta: RunEta | undefined, elapsedMs: number): boolean {
	if (!table || !eta || eta.p80Minutes === undefined || elapsedMs <= eta.p80Minutes * 60_000) return false;
	return !lookupAt(table, eta, 0, elapsedMs)?.timed;
}

const words = (left: ReturnType<typeof lookupEta>): string => {
	if (!left) return "";
	const [low, high] = [Math.round(left.minutes.p50), Math.round(left.minutes.p80)];
	return `eta ~${low === high ? low : `${low}-${high}`}m ~${tokens(left.tokens.p50)}`;
};

/** `eta ~12-20m ~1.2M` (one number when both round the same) for what is left after `turns` turns, `eta over p80` once the fork has run past the p80 minutes of its start estimate with no elapsed-time data to go on, else "". */
export function etaText(table: EtaTable | undefined, eta: RunEta | undefined, turns: number, elapsedMs: number): string {
	if (!table || !eta) return "";
	if (isOverdue(table, eta, elapsedMs)) return OVERDUE;
	return words(lookupAt(table, eta, turns, elapsedMs));
}

type Left = ReturnType<typeof lookupEta>;

/** The estimate with the most minutes left, with the highest p80 minutes of all of them. */
function longestLeft(lefts: Left[]): Left {
	const longest = lefts.reduce<Left>((most, left) => (left && (!most || left.minutes.p50 > most.minutes.p50) ? left : most), undefined);
	if (!longest) return undefined;
	return { ...longest, minutes: { ...longest.minutes, p80: Math.max(...lefts.map((left) => left?.minutes.p80 ?? 0)) } };
}

/** The ETA words of a team: the longest of its own estimate and the estimate of each live member, or its own with no members. */
export function teamEta(table: EtaTable | undefined, team: Run, members: Run[], now: number): string {
	if (!table || !team.eta) return "";
	const live = members.filter((member) => member.state === "running" && !member.queued);
	if ([team, ...live].some((run) => isOverdue(table, run.eta, now - run.startedAt))) return OVERDUE;
	const lefts = [lookupAt(table, team.eta, team.turnsUsed ?? 0, now - team.startedAt), ...live.map((member) => lookupAt(table, member.eta, member.turnsUsed ?? 0, now - member.startedAt))];
	return words(longestLeft(lefts));
}

type Staffer = Pick<Run, "name" | "task" | "work" | "state" | "startedAt" | "turnsUsed" | "eta" | "queued">;

/** The ETA words of the live fork that staffs `row`: `eta over p80` where any is past its p80 minutes, else the one with the most minutes left, else "". */
export function staffEta(table: EtaTable | undefined, row: WorkRow, rows: WorkRow[], forks: Staffer[], now: number): string {
	const staff = ownForks(row, rows, forks).filter((own) => own.state === "running" && !own.queued);
	const overdue = staff.find((fork) => fork.eta && isOverdue(table, fork.eta, now - fork.startedAt));
	if (overdue) return OVERDUE;
	if (!table) return "";
	return words(longestLeft(staff.map((fork) => lookupAt(table, fork.eta, fork.turnsUsed ?? 0, now - fork.startedAt))));
}
