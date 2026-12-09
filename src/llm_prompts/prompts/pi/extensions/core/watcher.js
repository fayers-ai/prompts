// The prompts, transcript delta and findings of the memory and maintenance watchers, cheap models that read each lead turn. Keep it free of pi imports.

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
/** @typedef {"maintenance" | "memory"} WatcherName */
/** Each watcher's label, settings table, reply keys, key meanings and note labels, the memory one as a list. */
export const WATCHERS = {
	maintenance: {
		label: "Maintenance watcher",
		table: "maintenance",
		keys: '"frustration": F, "ignored_issue": F, "setup_problem": F',
		meaning:
			"frustration: the user is annoyed or repeats a correction. ignored_issue: a problem the turn raised that no later step acted on. setup_problem: a fault in the agent's tools, hooks, prompts or memory, not in the user's code.",
		kinds: [
			["frustration", "frustration"],
			["ignored_issue", "ignored issue"],
			["setup_problem", "setup problem"],
		],
	},
	memory: {
		label: "Memory watcher",
		table: "memory",
		keys: '"memory_candidates": [F]',
		meaning: "memory_candidates: a lasting user preference or fact a later session should remember.",
		kinds: [["memory_candidates", "memory candidate"]],
	},
};
/** @param {WatcherName} name */
export const budgetReached = (name) => `${WATCHERS[name].label}: ${WATCHERS[name].table}.watcher_budget_usd is spent, so the watcher is off for this session.`;
/** @param {WatcherName} name */
export const missingModel = (name) => `${WATCHERS[name].label}: ${WATCHERS[name].table}.watcher_model is not set, so the watcher is off. It never uses the main model.`;
/**
 * The system prompt asking for the reply keys of the named watchers.
 * @param {WatcherName[]} names
 */
export const watcherPrompt = (names) =>
	[
		"You watch one turn of a coding agent's session. You see the user's message, the agent's replies, and its tool calls and results.",
		`Reply with only JSON: {${names.map((name) => WATCHERS[name].keys).join(", ")}}, where each F is null or {"quote": "<exact text from the turn>", "confidence": <0 to 1>}.`,
		...names.map((name) => WATCHERS[name].meaning),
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
 * The note lines of each named watcher for the findings over the confidence threshold, or undefined when the reply holds no valid JSON object.
 * @param {string} reply the model's reply text
 * @param {WatcherName[]} names
 * @returns {Record<string, string[]> | undefined}
 */
export function findingLines(reply, names) {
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
		names.map((name) => [name, WATCHERS[name].kinds.flatMap(([key, label]) => listed(key).map((/** @type {{ quote: string }} */ each) => `- ${label}: ${JSON.stringify(each.quote)}`))]),
	);
}

/**
 * The note text for the watchers' lines, or undefined with none.
 * @param {string[]} lines
 */
export const watcherNote = (lines) =>
	lines.length
		? ["Watcher: a cheap model flagged these in recent turns:", ...lines, "MUST check each one. Fix a real problem or track it. A memory candidate is a suggestion: write it only after the memory rules' search."].join("\n")
		: undefined;
