// Shared by the pi extension and the Claude Code mod: the prompt, transcript delta and findings of the maintenance watcher, a cheap model that reads each lead turn. Keep it free of pi and Claude Code imports.

export const MAX_PART_CHARS = 2000;
export const MIN_CONFIDENCE = 0.7;
export const MAX_OUTPUT_TOKENS = 1000;
export const BUDGET_REACHED = "Maintenance watcher: maintenance.watcher_budget_usd is spent, so the watcher is off for this session.";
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
export const MISSING_MODEL = "Maintenance watcher: maintenance.watcher_model is not set, so the watcher is off. It never uses the main model.";
export const WATCHER_PROMPT = [
	"You watch one turn of a coding agent's session for problems in its setup. You see the user's message, the agent's replies, and its tool calls and results.",
	'Reply with only JSON: {"frustration": F, "ignored_issue": F, "setup_problem": F, "memory_candidates": [F]}, where each F is null or {"quote": "<exact text from the turn>", "confidence": <0 to 1>}.',
	"frustration: the user is annoyed or repeats a correction. ignored_issue: a problem the turn raised that no later step acted on. setup_problem: a fault in the agent's tools, hooks, prompts or memory, not in the user's code.",
	"memory_candidates: a lasting user preference or fact a later session should remember.",
].join("\n");

const KINDS = [
	["frustration", "frustration"],
	["ignored_issue", "ignored issue"],
	["setup_problem", "setup problem"],
];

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
 * The note lines for the findings over the confidence threshold, memory candidates only when suggested, or undefined when the reply holds no valid JSON object.
 * @param {string} reply the model's reply text
 * @param {boolean} suggestMemories
 * @returns {string[] | undefined}
 */
export function findingLines(reply, suggestMemories) {
	let findings;
	try {
		findings = JSON.parse(/\{[\s\S]*\}/.exec(reply)?.[0] ?? "");
	} catch {
		return undefined;
	}
	/** @param {any} finding */
	const strong = (finding) => finding && typeof finding.quote === "string" && Number(finding.confidence) >= MIN_CONFIDENCE;
	/** @param {string} label @param {{ quote: string }} finding */
	const line = (label, finding) => `- ${label}: ${JSON.stringify(finding.quote)}`;
	return [
		...KINDS.flatMap(([key, label]) => (strong(findings?.[key]) ? [line(label, findings[key])] : [])),
		...(suggestMemories && Array.isArray(findings?.memory_candidates) ? findings.memory_candidates.filter(strong).map((/** @type {{ quote: string }} */ each) => line("memory candidate", each)) : []),
	];
}

/**
 * The note text for the watcher's lines, or undefined with none.
 * @param {string[]} lines
 */
export const watcherNote = (lines) =>
	lines.length
		? ["Maintenance watcher: a cheap model flagged these in recent turns:", ...lines, "MUST check each one. Fix a real problem or track it. A memory candidate is a suggestion: write it only after the memory rules' search."].join("\n")
		: undefined;
