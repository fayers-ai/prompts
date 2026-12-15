// The cost, budget, saved state and user-turn counts of the watchers. Keep it free of pi imports.
/** @import { Watcher } from "./registry.js" */

export const MAX_OUTPUT_TOKENS = 1000;
export const FRAMING_TOKENS = 100;
export const WATCHER_EVENT = "maintenance-watcher:call";
/** The event pi-context emits with `{ fork, turn }`, a fork's name and the delta of its settled turn, for the fork watchers to check. */
export const FORK_TURN_EVENT = "llm-prompts:fork-turn";
/** The watchers that also check each fork's turns. The rest check only the lead's. */
export const FORK_WATCHERS = new Set(["maintenance", "memory"]);
/**
 * The most a watcher call can cost in USD: one input token per UTF-8 byte of the request plus FRAMING_TOKENS, and the full output, at the model's per-million-token rates. Zero without rates.
 * @param {{ input?: number, output?: number } | undefined} cost
 * @param {string[]} request the system prompt and messages
 */
export const maxCallCost = (cost, request) => {
	const tokens = FRAMING_TOKENS + request.reduce((sum, text) => sum + new TextEncoder().encode(text).length, 0);
	return (tokens * (cost?.input ?? 0) + MAX_OUTPUT_TOKENS * (cost?.output ?? 0)) / 1_000_000;
};
/** @param {Watcher} watcher */
export const budgetReached = (watcher) => `${watcher.label}: ${watcher.settings.budget} is spent, so the watcher is off for this session.`;
/** @param {Watcher} watcher */
export const missingModel = (watcher) => `${watcher.label}: ${watcher.settings.model} is not set, so the watcher is off. It never uses the main model.`;
export const STATE_ENTRY = "watcher-state";
export const RECENT_FINDINGS = 10;

/** @typedef {{ spent: number, calls: number, found: number, recent: string[], exhausted: boolean, missingNoted: boolean }} WatcherState */

/** @returns {WatcherState} */
export const freshState = () => ({ spent: 0, calls: 0, found: 0, recent: [], exhausted: false, missingNoted: false });

/**
 * Each watcher's state from the last watcher-state entry of the branch, with a fresh missing-model note, or none without one.
 * @param {readonly { type: string, customType?: string, data?: unknown }[]} branch
 * @returns {Record<string, WatcherState>}
 */
export function savedStates(branch) {
	const saved = branch.filter((entry) => entry.type === "custom" && entry.customType === STATE_ENTRY).at(-1)?.data;
	if (!saved || typeof saved !== "object") return {};
	return Object.fromEntries(
		Object.entries(saved).map(([name, /** @type {any} */ each]) => [
			name,
			{ ...freshState(), spent: Number(each?.spent) || 0, calls: Number(each?.calls) || 0, recent: Array.isArray(each?.recent) ? each.recent.map(String) : [], found: Number(each?.found) || (Array.isArray(each?.recent) ? each.recent.length : 0), exhausted: each?.exhausted === true },
		]),
	);
}

/** The `index`th of `count` even shares of `value`, each cut by `part`, the last taking the remainder so the shares sum to `value`.
 * @param {number} value
 * @param {number} index
 * @param {number} count
 */
export const shareOf = (value, index, count, part = (/** @type {number} */ each) => each) => (index < count - 1 ? part(value / count) : value - part(value / count) * (count - 1));

/** @typedef {"spent" | "off" | "blocked" | "dry" | "on"} WatcherStateCode */

/**
 * A watcher's state code, the one source of both the `/watcher` text and the watchers line.
 * @param {Watcher} watcher
 * @param {boolean} exhausted
 * @param {boolean} watching
 * @param {string | undefined} problem
 * @returns {WatcherStateCode}
 */
export const watcherState = ({ dry }, exhausted, watching, problem) => (exhausted ? "spent" : !watching ? "off" : problem ? "blocked" : dry ? "dry" : "on");

/**
 * A watcher's status text for `/watcher`.
 * @param {WatcherStateCode} state
 * @param {string | undefined} problem
 */
export const watcherStatus = (state, problem) => ({ spent: "budget spent", off: "off", blocked: `blocked, ${problem}`, dry: "on (dry run)", on: "on" })[state];

/** @typedef {{name: string, run?: number}} Counted */

/** Counts user turns per watcher since the session start or its last finding, so a watcher with `run` is asked only once that many turns have passed. */
export function userTurns() {
	/** @type {Map<string, number>} */
	const counts = new Map();
	return {
		/**
		 * Counts a user turn for each watcher and returns whether a watcher has had enough turns.
		 * @param {Counted[]} watchers
		 */
		spoke(watchers) {
			for (const watcher of watchers) counts.set(watcher.name, (counts.get(watcher.name) ?? 0) + 1);
			return (/** @type {Counted} */ watcher) => (counts.get(watcher.name) ?? 0) >= (watcher.run ?? 0);
		},
		/**
		 * Wraps a charge so a watcher's finding resets its count.
		 * @template {Counted} W
		 * @template {unknown[]} A
		 * @param {(watcher: W, ...rest: A) => string[]} charge
		 * @returns {(watcher: W, ...rest: A) => string[]}
		 */
		counted(charge) {
			return (watcher, ...rest) => {
				const lines = charge(watcher, ...rest);
				if (lines.length) counts.set(watcher.name, 0);
				return lines;
			};
		},
	};
}
