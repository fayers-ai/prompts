// The registry, prompts, transcript delta and findings of the watchers, cheap models that read each lead turn. Keep it free of pi imports.

export const MAX_PART_CHARS = 2000;
export const MIN_CONFIDENCE = 0.7;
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
const WATCHED_ROLES = new Set(["user", "assistant", "toolResult"]);
/**
 * @typedef {{ name: string, label: string, scope: "lead" | "maintenance", on: boolean, model: string, budget: number, kinds: [string, string][], keys: string, meaning: string, settings: { model: string, budget: string }, sessionEntry?: string, wakes: boolean }} Watcher
 * A watcher: its label, where it runs, whether it is on, its `<provider>/<id>` model and USD budget, its reply keys with their note labels and meanings, its model and budget setting names, the custom type of the session entry that saves its findings, if any, and whether its findings wake an idle lead.
 */
/** The built-in watchers, each with its pi-context/forks.json on, model and budget keys and its config.toml table. */
const BUILT_IN = [
	{
		name: "maintenance",
		label: "Maintenance watcher",
		scope: "maintenance",
		table: "maintenance",
		forks: ["maintenanceWatcher", "watcherModel", "watcherBudgetUsd"],
		flags: {
			frustration: "the user is annoyed or repeats a correction.",
			ignored_issue: "a problem the turn raised that no later step acted on.",
			setup_problem: "a fault in the agent's tools, hooks, prompts or memory, not in the user's code.",
		},
	},
	{
		name: "memory",
		label: "Memory watcher",
		scope: "lead",
		table: "memory",
		forks: ["memoryWatcher", "memoryWatcherModel", "memoryWatcherBudgetUsd"],
		flags: { memory_candidates: "a lasting user preference or fact a later session should remember." },
		lists: ["memory_candidates"],
		labels: { memory_candidates: "memory candidate" },
		sessionEntry: "memory-candidates",
		wakes: false,
	},
];

/**
 * A watcher entry from its flags, each flag key a reply key whose note label is the key with spaces, unless `labels` names one, and whose reply is a list where `lists` names it.
 * @param {{ name: string, label: string, scope: "lead" | "maintenance", flags: Record<string, string>, lists?: string[], labels?: Record<string, string>, sessionEntry?: string, wakes?: boolean }} spec
 * @param {{ on: boolean, model: string, budget: number, settings: { model: string, budget: string } }} config
 * @returns {Watcher}
 */
const watcherOf = ({ name, label, scope, flags, lists = [], labels = {}, sessionEntry, wakes = true }, config) => ({
	name,
	label,
	scope,
	sessionEntry,
	wakes,
	...config,
	kinds: Object.keys(flags).map((key) => [key, labels[key] ?? key.replaceAll("_", " ")]),
	keys: Object.keys(flags)
		.map((key) => `${JSON.stringify(key)}: ${lists.includes(key) ? "[F]" : "F"}`)
		.join(", "),
	meaning: Object.entries(flags)
		.map(([key, text]) => `${key}: ${text}`)
		.join(" "),
});

/**
 * The built-in watchers, then each valid `watchers` entry of pi-context/forks.json whose name is new, from `read`, which returns a forks.json value by key.
 * @param {(key: string) => unknown} read
 * @returns {Watcher[]}
 */
export function watcherRegistry(read) {
	const builtIn = BUILT_IN.map((spec) => {
		const [on, model, budget] = spec.forks.map(read);
		const settings = { model: `${spec.table}.watcher_model`, budget: `${spec.table}.watcher_budget_usd` };
		return watcherOf(/** @type {any} */ (spec), { on: on === true, model: String(model ?? ""), budget: Number(budget ?? 0), settings });
	});
	const names = new Set(builtIn.map(({ name }) => name));
	const custom = [read("watchers") ?? []].flat().flatMap((/** @type {any} */ entry) => {
		const valid = typeof entry?.name === "string" && entry.flags && typeof entry.flags === "object" && Object.keys(entry.flags).length && !names.has(entry.name);
		if (!valid) return [];
		names.add(entry.name);
		const settings = { model: `watchers.${entry.name}.model`, budget: `watchers.${entry.name}.budget_usd` };
		const spec = { name: entry.name, label: String(entry.label ?? `${entry.name} watcher`), scope: entry.scope === "maintenance" ? "maintenance" : "lead", flags: entry.flags, sessionEntry: entry.sessionEntry || undefined };
		return [watcherOf(/** @type {any} */ (spec), { on: entry.enabled !== false, model: String(entry.model ?? ""), budget: Number(entry.budgetUsd ?? 0), settings })];
	});
	return [...builtIn, ...custom];
}
/** @param {Watcher} watcher */
export const budgetReached = (watcher) => `${watcher.label}: ${watcher.settings.budget} is spent, so the watcher is off for this session.`;
/** @param {Watcher} watcher */
export const missingModel = (watcher) => `${watcher.label}: ${watcher.settings.model} is not set, so the watcher is off. It never uses the main model.`;
/**
 * The system prompt asking for the reply keys of these watchers.
 * @param {Watcher[]} watchers
 */
export const watcherPrompt = (watchers) =>
	[
		"You watch one turn of a coding agent's session. You see the user's message, the agent's replies, and its tool calls and results.",
		`Reply with only JSON: {${watchers.map(({ keys }) => keys).join(", ")}}, where each F is null or {"quote": "<exact text from the turn>", "confidence": <0 to 1>}.`,
		...watchers.map(({ meaning }) => meaning),
	].join("\n");

/** @param {string} text */
const cap = (text) => (text.length > MAX_PART_CHARS ? `${text.slice(0, MAX_PART_CHARS)}...` : text);

/**
 * One transcript line for a user, assistant or tool result message, without thinking. Each text block and tool call is capped, and a tool result as a whole. Undefined for any other message or one with nothing to show.
 * @param {{ role: string, content?: unknown, toolName?: string }} message
 */
export function deltaLine(message) {
	if (!WATCHED_ROLES.has(message.role)) return undefined;
	const blocks = typeof message.content === "string" ? [{ type: "text", text: message.content }] : Array.isArray(message.content) ? message.content : [];
	const parts = blocks.flatMap((block) =>
		block.type === "text" && block.text ? [cap(block.text)] : block.type === "toolCall" ? [`call ${block.name} ${cap(JSON.stringify(block.arguments ?? {}))}`] : [],
	);
	if (!parts.length) return undefined;
	if (message.role !== "toolResult") return `${message.role}: ${parts.join("\n")}`;
	return cap(`${`result ${message.toolName ?? ""}`.trim()}: ${parts.join("\n")}`);
}

/**
 * @typedef {{ kind: string, quote: string }} Finding
 * A finding: its reply key and the quote from the turn.
 */
/**
 * The findings of each named watcher over the confidence threshold, or undefined when the reply holds no valid JSON object.
 * @param {string} reply the model's reply text
 * @param {Watcher[]} watchers
 * @returns {Record<string, Finding[]> | undefined}
 */
export function watcherFindings(reply, watchers) {
	let findings;
	try {
		findings = JSON.parse(/\{[\s\S]*\}/.exec(reply)?.[0] ?? "");
	} catch {
		return undefined;
	}
	/** @param {any} finding */
	const strong = (finding) => finding && typeof finding.quote === "string" && Number(finding.confidence) >= MIN_CONFIDENCE;
	/** @param {string} key */
	const listed = (key) => [findings?.[key]].flat().filter(strong);
	return Object.fromEntries(
		watchers.map(({ name, kinds }) => [name, kinds.flatMap(([kind]) => listed(kind).map((/** @type {{ quote: string }} */ each) => ({ kind, quote: each.quote })))]),
	);
}

/**
 * The note line formatter for a watcher's findings.
 * @param {Watcher} watcher
 */
export const findingLine = (watcher) => (/** @type {Finding} */ { kind, quote }) => `- ${new Map(watcher.kinds).get(kind)}: ${JSON.stringify(quote)}`;

/**
 * The note text for the watchers' lines, or undefined with none.
 * @param {string[]} lines
 */
export const watcherNote = (lines) =>
	lines.length
		? ["Watcher: a cheap model flagged these in recent turns:", ...lines, "MUST check each one. Fix a real problem or track it. A memory candidate is a suggestion: write it only after the memory rules' search."].join("\n")
		: undefined;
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
