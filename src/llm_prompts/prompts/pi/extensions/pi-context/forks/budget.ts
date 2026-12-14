// Holds a background fork to the turn budget its lead gave with the `turns` parameter of fork, fork_resume or fork_steer, or TEAM_TURNS for a team started or given a new task without one: a writer or team is steered to wrap up once wrapUpTurns of its limit or fewer turns are left, and once its child has taken that many turns, it is steered once to reply with its state.
import { Type } from "typebox";
import type { Watchable } from "../live-view.ts";
import { isLive, type Registry } from "../registry.ts";

export const BUDGET_STEER = "You have used your turn budget. Stop now: commit and push what works, then call reply with what is done and what is left. Do not start new work.";

export const WRAP_UP_TURNS = 8;

/** The turns left at which a fork with `limit` turns is steered to wrap up: 40% of the limit, at least WRAP_UP_TURNS, so a publish has room. */
export const wrapUpTurns = (limit: number) => Math.max(WRAP_UP_TURNS, Math.round(0.4 * limit));

/** The wrap-up steer for a fork with `left` turns left, which pushes its own branch when `pushes`, else lands by commit. */
export const wrapUpSteer = (left: number, pushes: boolean) => `You have ${left} turns left in your budget. Stop editing now: ${pushes ? "run the checks and the leak scan, then commit, then publish as your task says (by default, in this order: contribute sync first, so any rebase happens before review, then pr-review once, then contribute ready). Your task's own instructions win over this note" : "run the checks, then commit"}.`;

const WRAP_UP_ROLES = new Set(["writer", "team"]);

export const TURNS_PARAM = Type.Optional(Type.Integer({ minimum: 1, description: "Turn budget: after this many more turns the fork is told to stop and reply with its state" }));

/** The turn budget a team fork gets when it starts, or takes a new task, without `turns`. */
export const TEAM_TURNS = 60;

/** The turn limit a fork of role `role` starts a task with: `turns`, else TEAM_TURNS for a team. */
export const startTurns = (role: string, turns: number | undefined): number | undefined => turns ?? (role === "team" ? TEAM_TURNS : undefined);

/** The turn limit, counted on the turns run `runId` has used, that a budget of `turns` more turns gives, or undefined without one. */
export const budgetTurns = (registry: Registry, runId: string, turns: number | undefined): number | undefined => turns && (registry.get(runId)?.turnsUsed ?? 0) + turns;

/** Counts the turns of the child of run `runId` on the run, steers a writer or team once with wrapUpSteer on the first turn with wrapUpTurns of the turns its budget granted or fewer left before its `turnLimit`, and steers it with BUDGET_STEER when they reach the run's `turnLimit`, again on each later turn until the child accepts the steer, until the run ends. */
export function watchBudget(registry: Registry, runId: string, child: Watchable & { steer(text: string): Promise<string | undefined> }): void {
	let steering = false;
	let wrappedLimit: number | undefined;
	let grantedFor: number | undefined;
	let granted = 0;
	const offChild = child.watch((record) => {
		if (record.type !== "message_end" || record.message?.role !== "assistant") return;
		const turns = (registry.get(runId)?.turnsUsed ?? 0) + 1;
		const run = registry.update(runId, { turnsUsed: turns });
		const limit = run?.turnLimit;
		if (limit !== undefined && limit !== grantedFor) {
			grantedFor = limit;
			granted = limit - (turns - 1);
		}
		if (limit !== undefined && turns < limit && limit - turns <= wrapUpTurns(granted) && wrappedLimit !== limit && WRAP_UP_ROLES.has(run?.role ?? "")) {
			wrappedLimit = limit;
			void child.steer(wrapUpSteer(limit - turns, Boolean(run?.tree?.own))).catch(() => undefined);
		}
		if (limit === undefined || turns < limit || steering) return;
		steering = true;
		const delivered = () => registry.get(runId)?.turnLimit === limit && registry.update(runId, { turnLimit: undefined });
		void child.steer(BUDGET_STEER).then((refused) => refused === undefined && delivered(), () => undefined).finally(() => (steering = false));
	});
	const offRun = registry.onChange((run) => {
		if (run.id !== runId || isLive(run)) return;
		offChild();
		offRun();
	});
}
