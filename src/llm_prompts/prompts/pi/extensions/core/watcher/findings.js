// The transcript delta a watcher reads, and the findings, note lines and grouped asks of its replies. Keep it free of pi imports.
/** @import { Watcher } from "./registry.js" */
import { MAX_OUTPUT_TOKENS } from "./state.js";

export const MAX_PART_CHARS = 2000;
export const MIN_CONFIDENCE = 0.7;
export const MAX_QUOTE_CHARS = 200;
export const INVALID_JSON = "the reply is not valid JSON";
/** The failure of a reply cut off at the output token cap. */
export const CAP_FAILURE = `the reply hit the ${MAX_OUTPUT_TOKENS}-token cap`;
const WATCHED_ROLES = new Set(["user", "assistant", "toolResult"]);

/**
 * Asks for a group of watchers. A reply that is not valid JSON or hit the token cap from a shared call is asked again once for each watcher alone, and a watcher whose ask gives nothing is left out. Each call comes back with its watchers, and `retried` where its reply was asked again.
 * @template {{ failure?: string }} Call
 * @param {(watchers: Watcher[]) => Promise<Call | undefined>} ask
 * @param {Watcher[]} watchers
 * @returns {Promise<{ watchers: Watcher[], call: Call, retried: boolean }[]>}
 */
export async function askGrouped(ask, watchers) {
	const call = await ask(watchers);
	if (!call) return [];
	if ((call.failure !== INVALID_JSON && call.failure !== CAP_FAILURE) || watchers.length < 2) return [{ watchers, call, retried: false }];
	const alone = await Promise.all(watchers.map(async (watcher) => ({ watchers: [watcher], call: await ask([watcher]), retried: false })));
	return [{ watchers, call, retried: true }, ...alone.flatMap(({ call, ...each }) => (call ? [{ ...each, call }] : []))];
}


/** @param {string} text */
const cap = (text) => (text.length > MAX_PART_CHARS ? `${text.slice(0, MAX_PART_CHARS)}...` : text);

/**
 * One transcript line for a user, assistant or tool result message, without thinking. Each text block and tool call is capped, and each line break inside a text block is indented so a line there never starts like a message, and a tool result as a whole. Undefined for any other message or one with nothing to show.
 * @param {{ role: string, content?: unknown, toolName?: string }} message
 * @param {string} [userLabel] the label for a user message, `lead` in a fork, whose user messages come from its lead
 */
export function deltaLine(message, userLabel = "user") {
	if (!WATCHED_ROLES.has(message.role)) return undefined;
	const blocks = typeof message.content === "string" ? [{ type: "text", text: message.content }] : Array.isArray(message.content) ? message.content : [];
	const parts = blocks.flatMap((block) =>
		block.type === "text" && typeof block.text === "string" && block.text ? [cap(block.text).replace(/\n/g, "\n ")] : block.type === "toolCall" ? [`call ${block.name} ${cap(JSON.stringify(block.arguments ?? {}))}`] : [],
	);
	if (!parts.length) return undefined;
	if (message.role !== "toolResult") return `${message.role === "user" ? userLabel : message.role}: ${parts.join("\n")}`;
	return cap(`${`result ${message.toolName ?? ""}`.trim()}: ${parts.join("\n")}`);
}

/** The object text with each raw control character inside a string escaped, as a quote copied from a turn holds raw newlines and tabs. @param {string} text */
const escapeControls = (text) => text.replace(/"(?:[^"\\]|\\.)*"/gs, (string) => string.replace(/\p{Cc}/gu, (char) => JSON.stringify(char).slice(1, -1)));

/** The JSON object in a watcher's reply, or undefined when it holds none. @param {string} reply @returns {Record<string, any> | undefined} */
export function replyObject(reply) {
	for (let start = reply.indexOf("{"); start !== -1; start = reply.indexOf("{", start + 1)) {
		const end = balancedEnd(reply, start);
		if (end === -1) continue;
		for (const text of [reply.slice(start, end + 1), escapeControls(reply.slice(start, end + 1))]) {
			try {
				const value = JSON.parse(text);
				if (value && typeof value === "object" && !Array.isArray(value)) return value;
			} catch {}
		}
	}
	return undefined;
}

/** The index of the brace closing the one at `start`, skipping braces inside strings, or -1. @param {string} text @param {number} start */
function balancedEnd(text, start) {
	let depth = 0;
	for (const token of text.slice(start).matchAll(/"(?:[^"\\]|\\.)*"|[{}]/gs)) {
		if (token[0] === "{") depth++;
		else if (token[0] === "}" && --depth === 0) return start + token.index;
	}
	return -1;
}

/**
 * @typedef {{ kind: string, quote: string }} Finding
 * A finding: its reply key and the quote from the turn.
 */
/**
 * The quote, or when over MAX_QUOTE_CHARS its start cut at a word boundary with "..." added.
 * @param {string} quote
 */
function clipQuote(quote) {
	if (quote.length <= MAX_QUOTE_CHARS) return quote;
	const room = quote.slice(0, MAX_QUOTE_CHARS - 3);
	const boundary = quote[MAX_QUOTE_CHARS - 3] === " " ? room : room.slice(0, room.lastIndexOf(" "));
	return `${(boundary || room).trimEnd()}...`;
}

/** @param {string} text */
const squash = (text) => text.replace(/\s+/g, " ").trim();

/** The text of the user messages in a turn of delta lines, with whitespace squashed. @param {string} turn */
const userText = (turn) =>
	squash(
		turn
			.split(/\n(?=(?:user|assistant): |call \S+ |result )/)
			.filter((part) => part.startsWith("user: "))
			.map((part) => part.slice("user: ".length))
			.join(" "),
	);

/** Kinds about what the user said, so any watcher keeps one only when its quote is in a user message. */
const USER_KINDS = new Set(["user_complaint", "unmet_order", "memory_candidates"]);

/**
 * The findings of each named watcher over the confidence threshold, or undefined when the reply holds no valid JSON object.
 * @param {string} reply the model's reply text
 * @param {Watcher[]} watchers
 * @param {string} [turn] the turn the reply is about. A watcher with `userQuotes` keeps only findings whose quote is text of a user message in it.
 * @returns {Record<string, Finding[]> | undefined}
 */
export function watcherFindings(reply, watchers, turn) {
	const findings = replyObject(reply);
	if (!findings) return undefined;
	/** @param {any} finding */
	const strong = (finding) => finding && typeof finding.quote === "string" && Number(finding.confidence) >= MIN_CONFIDENCE;
	/** @param {string} key */
	const listed = (key) => [findings?.[key]].flat().filter(strong);
	return Object.fromEntries(
		watchers.map(({ name, kinds, userQuotes }) => [
			name,
			(() => {
				const seen = new Set();
				return kinds.flatMap(([kind]) =>
					listed(kind)
						.filter((/** @type {{ quote: string }} */ each) => !(userQuotes || USER_KINDS.has(kind)) || turn === undefined || userText(turn).includes(squash(each.quote)))
						.filter((/** @type {{ quote: string }} */ each) => !userQuotes || !seen.has(squash(each.quote)) && seen.add(squash(each.quote)))
						.map((/** @type {{ quote: string }} */ each) => ({ kind, quote: clipQuote(each.quote) })),
				);
			})(),
		]),
	);
}

/**
 * The note line formatter for a watcher's findings.
 * @param {Watcher} watcher
 */
export const findingLine = (watcher) => (/** @type {Finding} */ { kind, quote }) => `- ${watcher.dry ? "would: " : ""}${new Map(watcher.kinds).get(kind)}: ${JSON.stringify(quote)}`;

/**
 * The note text for the watchers' lines, or undefined with none. A line not starting with "- " is what a flagging watcher tells the lead to do, given once after the findings.
 * A memory candidate line names the distill watcher only where one is live.
 * @param {string[]} lines
 * @param {boolean} [distill]
 */
export const watcherNote = (lines, distill = true) =>
	lines.length
		? ["Watcher: a cheap model flagged these in recent turns:", ...lines.filter((line) => line.startsWith("- ")), `MUST check each one. Fix a real problem or track it. A memory candidate is a suggestion: write it only after the memory rules' search${distill ? ", unless the distill watcher already added it" : ""}.`, ...new Set(lines.filter((line) => !line.startsWith("- ")))].join("\n")
		: undefined;
