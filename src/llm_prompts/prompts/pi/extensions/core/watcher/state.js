// The cost, budget and saved state of the watchers. Keep it free of pi imports.
/** @import { Watcher } from "./registry.js" */

export const MAX_OUTPUT_TOKENS = 1000;
export const FRAMING_TOKENS = 100;
export const WATCHER_EVENT = "maintenance-watcher:call";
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

/** @typedef {{ spent: number, calls: number, recent: string[], exhausted: boolean, missingNoted: boolean }} WatcherState */

/** @returns {WatcherState} */
export const freshState = () => ({ spent: 0, calls: 0, recent: [], exhausted: false, missingNoted: false });

/**
 * Each watcher's state from the last watcher-state entry of the branch, with a fresh missing-model note, or none without one.
 * @param {{ type: string, customType?: string, data?: unknown }[]} branch
 * @returns {Record<string, WatcherState>}
 */
export function savedStates(branch) {
	const saved = branch.filter((entry) => entry.type === "custom" && entry.customType === STATE_ENTRY).at(-1)?.data;
	if (!saved || typeof saved !== "object") return {};
	return Object.fromEntries(
		Object.entries(saved).map(([name, /** @type {any} */ each]) => [
			name,
			{ ...freshState(), spent: Number(each?.spent) || 0, calls: Number(each?.calls) || 0, recent: Array.isArray(each?.recent) ? each.recent.map(String) : [], exhausted: each?.exhausted === true },
		]),
	);
}

/** The `index`th of `count` even shares of `value`, each cut by `part`, the last taking the remainder so the shares sum to `value`.
 * @param {number} value
 * @param {number} index
 * @param {number} count
 */
export const shareOf = (value, index, count, part = (/** @type {number} */ each) => each) => (index < count - 1 ? part(value / count) : value - part(value / count) * (count - 1));

/**
 * A watcher's status word for `/watcher`.
 * @param {Watcher} watcher
 * @param {boolean} exhausted
 * @param {boolean} watching
 * @param {string | undefined} problem
 */
export const watcherStatus = ({ dry }, exhausted, watching, problem) =>
	exhausted ? "budget spent" : !watching ? "off" : problem ? `blocked, ${problem}` : dry ? "on (dry run)" : "on";
