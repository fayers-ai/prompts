// Holds a background fork to the turn budget its lead gave with the `turns` parameter of fork, fork_resume or fork_steer: once its child has taken that many turns, it is steered once to reply with its state.
import { Type } from "typebox";
import type { Watchable } from "../live-view.ts";
import { isLive, type Registry } from "../registry.ts";

export const BUDGET_STEER = "You have used your turn budget. Stop now: commit and push what works, then call reply with what is done and what is left. Do not start new work.";

export const TURNS_PARAM = Type.Optional(Type.Integer({ minimum: 1, description: "Turn budget: after this many more turns the fork is told to stop and reply with its state" }));

/** The turn limit, counted on the turns run `runId` has used, that a budget of `turns` more turns gives, or undefined without one. */
export const budgetTurns = (registry: Registry, runId: string, turns: number | undefined): number | undefined => turns && (registry.get(runId)?.turnsUsed ?? 0) + turns;

/** Counts the turns of the child of run `runId` on the run and steers it with BUDGET_STEER when they reach the run's `turnLimit`, again on each later turn until the child accepts the steer, until the run ends. */
export function watchBudget(registry: Registry, runId: string, child: Watchable & { steer(text: string): Promise<string | undefined> }): void {
	let steering = false;
	const offChild = child.watch((record) => {
		if (record.type !== "message_end" || record.message?.role !== "assistant") return;
		const turns = (registry.get(runId)?.turnsUsed ?? 0) + 1;
		const limit = registry.update(runId, { turnsUsed: turns })?.turnLimit;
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
