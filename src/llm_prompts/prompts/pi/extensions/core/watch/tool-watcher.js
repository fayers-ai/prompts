// Runs a tool watcher through a child runner the host passes. Keep it free of host imports.
import { errorMessage } from "../value/index.js";
import { knownWork, toolWatcherMessage, toolWatcherPrompt, watcherFindings, INVALID_JSON } from "../watcher/index.js";

/** @typedef {import("../watcher/index.js").Watcher} Watcher */
/** @typedef {{ cost: number, inputTokens: number, outputTokens: number, found: Record<string, import("../watcher/index.js").Finding[]>, failure: string | undefined }} ToolWatcherCall */

/** @typedef {(call: { watcher: Watcher, model: string, message: string, maxCost: number, rates: { input?: number, output?: number } | undefined }) => Promise<{ usage: any, text: string, texts: string[], failure?: string }>} RunChild */

/**
 * Runs the watcher's child through `runChild` and returns its call with the child's usage, with a failed run or a reply that is not valid JSON as a failure, which `onBadReply` gets the raw reply of.
 * @param {RunChild} runChild
 * @param {Watcher} watcher
 * @param {string} model
 * @param {(usage: any) => void} appendUsage
 * @param {{ cwd: string, lines: string[], turn: string, known: string, maxCost: number, rates: { input?: number, output?: number } | undefined }} turn
 * @param {(raw: string) => void} onBadReply
 * @returns {Promise<ToolWatcherCall>}
 */
async function askToolWatcher(runChild, watcher, model, appendUsage, { cwd, lines, turn, known, maxCost, rates }, onBadReply) {
	try {
		const { usage, text, texts, failure } = await runChild({ watcher, model, message: toolWatcherMessage(cwd, lines, turn) + known, maxCost, rates });
		if (usage.input || usage.output || usage.cost.total) appendUsage(usage);
		const found = failure ? undefined : [text, ...[...texts].reverse()].map((each) => watcherFindings(each, [watcher])).find(Boolean);
		if (!failure && !found) onBadReply(text);
		return { cost: usage.cost.total, inputTokens: usage.input, outputTokens: usage.output, found: found ?? {}, failure: failure ?? (found ? undefined : INVALID_JSON) };
	} catch (error) {
		return { cost: 0, inputTokens: 0, outputTokens: 0, found: {}, failure: errorMessage(error) };
	}
}

/**
 * The follow-up that runs each tool watcher that runs after a watcher with finding lines, is on, has a model and can afford a call, one follow-up at a time, and returns each run's watcher and finding lines, none for a run that failed, and `follows` gives the tool watchers that run after a watcher, pushing each failure to `failures`. It records each child's usage with `pi.appendUsage`, reports each call, charges it to its watcher, adds the text of each context source it names to the child's message, and starts no child after session shutdown, even one whose context sources are still being read.
 * @template {{ cwd: string }} C
 * @template {{ provider: string, id: string, cost?: { input?: number, output?: number } }} M
 * @param {{ appendUsage: (entry: any) => void, on: (event: "session_shutdown", handler: () => void) => void }} pi
 * @param {{ watching: (ctx: C, watcher: Watcher) => boolean, watcherModel: (ctx: C, watcher: Watcher) => M | undefined, charge: (watcher: Watcher, call: ToolWatcherCall, index: number, count: number) => string[], affordable: (model: M, watchers: Watcher[], turn: string, known?: string, prompt?: string) => Watcher[], stateOf: (name: string) => { spent: number }, running?: Set<string>, refresh?: (ctx: C) => void }} budgets
 * @param {() => Watcher[]} registry
 * @param {(pi: any, watcher: string, model: M, call: ToolWatcherCall) => void} report
 * @param {RunChild} runChild the host's runner of a tool watcher's child
 * @param {(raw: string) => void} [onBadReply]
 */
export function toolFollowUp(pi, { watching, watcherModel, charge, affordable, stateOf, running, refresh }, registry, report, runChild, onBadReply = () => {}) {
	let [queue, ended] = [Promise.resolve(), false];
	pi.on("session_shutdown", () => {
		ended = true;
	});
	const toolWatchers = (/** @type {C} */ ctx, /** @type {Watcher} */ after) => registry().filter((each) => each.after === after.name && !each.dry && watching(ctx, each));
	/** @type {(ctx: C, after: Watcher, lines: string[], turn: string, failures: string[]) => Promise<{ watcher: Watcher, lines: string[] }[]>} */
	const followUp = async (ctx, after, lines, turn, failures) => {
		const tooled = lines.length && !ended ? toolWatchers(ctx, after) : [];
		const asked = await Promise.all(
			tooled.map(async (watcher) => {
				const [model, known] = [watcherModel(ctx, watcher), await knownWork([watcher], turn)];
				return model && affordable(model, [watcher], toolWatcherMessage(ctx.cwd, lines, turn), known, toolWatcherPrompt(watcher)).length ? [{ watcher, model, known }] : [];
			}),
		);
		const runs = await Promise.all(
			asked.flat().map(async ({ watcher, model, known }) => {
				if (ended) return [];
				const appendUsage = (/** @type {any} */ usage) => pi.appendUsage({ kind: "watcher", provider: model.provider, model: model.id, usage, note: watcher.name });
				const maxCost = watcher.budget > 0 ? watcher.budget - stateOf(watcher.name).spent : 0;
				running?.add(watcher.name);
				refresh?.(ctx);
				try {
					const call = await askToolWatcher(runChild, watcher, `${model.provider}/${model.id}`, appendUsage, { cwd: ctx.cwd, lines, turn, known, maxCost, rates: model.cost }, onBadReply);
					report(pi, watcher.name, model, call);
					const own = charge(watcher, call, 0, 1);
					if (call.failure) failures.push(`${watcher.label} call failed: ${call.failure}`);
					return [{ watcher, lines: call.failure ? [] : own }];
				} finally {
					running?.delete(watcher.name);
					refresh?.(ctx);
				}
			}),
		);
		return runs.flat();
	};
	/** @type {((...args: Parameters<typeof followUp>) => ReturnType<typeof followUp>) & { follows: typeof toolWatchers }} */
	const queued = Object.assign((/** @type {Parameters<typeof followUp>} */ ...args) => {
		const next = queue.then(() => followUp(...args));
		queue = next.then(() => undefined, () => undefined);
		return next;
	}, { follows: toolWatchers });
	return queued;
}
