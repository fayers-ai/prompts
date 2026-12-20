// Resolves the task ETA key of a fork once at its start, and words its ETA for fork_list, the work list and /status.
// Config: `eta.branch_types` in config.toml (installed as `branchTypes`)
import type { Run } from "../registry.ts";
import { tokens } from "../live-view.ts";
import type { Actual } from "./actuals.ts";
import { lookupEta, type EtaTable } from "./table.ts";
import { ownForks } from "../work/rows.ts";
import type { WorkRow } from "../work/store.ts";

export const WORK_TYPES = ["fix", "feature", "refactor", "docs", "test", "review", "research", "design", "chore"] as const;

/** What a fork keeps from its start: its estimate key, and the minutes the estimate gave as the median and as the 80th percentile. */
export type RunEta = { key: Actual["key"]; minutes?: number; p80Minutes?: number };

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
export function startEta(run: Parameters<typeof etaKeyOf>[0], askType: string | undefined, branchTypes: unknown, table: EtaTable | undefined): RunEta {
	const key = etaKeyOf(run, askType, branchTypes);
	const left = table && lookupEta(table, key, 0);
	return { key, ...(left && { minutes: left.minutes.p50, p80Minutes: left.minutes.p80 }) };
}

const OVERDUE = "eta over p80";

/** `eta ~12m ~1.2M` for what is left after `turns` turns, `eta over p80` once the fork has run past the p80 minutes of its start estimate, else "". */
export function etaText(table: EtaTable | undefined, eta: RunEta | undefined, turns: number, elapsedMs: number): string {
	if (!table || !eta) return "";
	if (eta.p80Minutes !== undefined && elapsedMs > eta.p80Minutes * 60_000) return OVERDUE;
	const left = lookupEta(table, eta.key, turns);
	return left ? `eta ~${Math.round(left.minutes.p50)}m ~${tokens(left.tokens.p50)}` : "";
}

type Staffer = Pick<Run, "name" | "task" | "work" | "state" | "startedAt" | "turnsUsed" | "eta">;

/** The ETA words of the live fork that staffs `row`: `eta over p80` where any is past its p80 minutes, else the one with the most minutes left, else "". */
export function staffEta(table: EtaTable | undefined, row: WorkRow, rows: WorkRow[], forks: Staffer[], now: number): string {
	const staff = ownForks(row, rows, forks).filter((own) => own.state === "running");
	const overdue = staff.find((fork) => fork.eta && etaText(table, fork.eta, 0, now - fork.startedAt) === OVERDUE);
	if (overdue) return OVERDUE;
	const left = (fork: Staffer) => (table && fork.eta ? lookupEta(table, fork.eta.key, fork.turnsUsed ?? 0)?.minutes.p50 : undefined) ?? -1;
	const longest = staff.reduce<Staffer | undefined>((most, fork) => (!most || left(fork) > left(most) ? fork : most), undefined);
	return longest ? etaText(table, longest.eta, longest.turnsUsed ?? 0, now - longest.startedAt) : "";
}
