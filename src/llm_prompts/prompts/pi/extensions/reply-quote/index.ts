// Shows a one-line `>` quote of the user message a reply answers on the first assistant text of a turn, and hides a quote the model wrote atop a message. The target is the user message that started the turn, not a steered ask answer sent mid-turn, or for a turn a fork result woke, the user message whose turn started that fork, following forks started in earlier wake turns back to it. That default quote shows only once per user message. A model-written quote, which may follow a leading emoji, picks the latest user message containing its first line instead, or the user message whose id it names, such as `> #u7`. A `> #u7` line later in a message, outside code fences, shows as that user message's quote, or is hidden when no message has that id. Each typed user message ends with its id, such as `[#u7]`, which the quote and the user message display leave out. Apart from that id, this is display only: the session and model context are unchanged.
// Features: reply-ids
import { branchOf } from "../pi-context/branch.ts";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { RESULTS_TYPE } from "../pi-context/background.ts";
import { NOTICE_TYPE } from "../pi-context/afk-state.ts";
import { LINKS_TYPE } from "../work.ts";

const MAX_QUOTE_CHARS = 80;
const MAX_WAKE_DEPTH = 5;
const FORK_TOOLS = ["fork", "fork_resume", "fork_steer"];
const WAKE_TYPES = [LINKS_TYPE, NOTICE_TYPE];

type Part = { type?: string; text?: string; name?: string; arguments?: { name?: unknown; code?: unknown } };
type Entry = { type: string; id?: string; customType?: string; content?: unknown; details?: { forks?: { name?: string }[]; wakes?: boolean }; message?: { role: string; content?: unknown } };

function text(content: unknown): string {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content.map((part) => (part?.type === "text" ? part.text : "")).join(" ");
}

const ID_TAG = /\s*\[#u(\d+)\]\s*$/;
const STEERED_ANSWER = /^(?:Answers:\n|Answer to \S+: )/;
const LEAD = String.raw`^\s*(\p{Extended_Pictographic}[^\s>]*\s*)?`;
const QUOTE_START = new RegExp(`${LEAD}>(.*)`, "u");
const normal = (raw: string) => raw.replace(/\s+/g, " ").trim();
const idOf = (entry: Entry) => (role(entry) === "user" ? ID_TAG.exec(text(entry.message?.content))?.[1] : undefined);
const role = (entry?: Entry) => (entry?.type === "message" ? entry.message?.role : undefined);
const quoteOf = (entry: Entry) => oneLine(text(entry.message?.content).replace(ID_TAG, "")) || undefined;

function lastIndex(entries: readonly Entry[], matches: (entry: Entry) => boolean, end = entries.length): number {
	for (let i = end - 1; i >= 0; i--) if (matches(entries[i])) return i;
	return -1;
}

function oneLine(raw: string): string {
	const line = normal(raw);
	return line.length > MAX_QUOTE_CHARS ? `${line.slice(0, MAX_QUOTE_CHARS - 3).trimEnd()}...` : line;
}

/** A fork digest naming its forks, a work wake or an AFK notice that was not sent as context only, not a context note such as a steering acknowledgement. */
const isWake = (entry: Entry) =>
	entry.type === "custom_message" && entry.details?.wakes !== false && (entry.customType === RESULTS_TYPE ? Boolean(entry.details?.forks?.length) : WAKE_TYPES.includes(entry.customType ?? ""));

/** The index of the entry that started the turn holding `entries[end]`: a user message other than a steered ask answer, or a custom message sent after a finished run. Of several such messages, the last fork, work or AFK wake counts, else the last message. */
function turnStart(entries: readonly Entry[], end: number): number {
	for (let i = end; i >= 0; i--) {
		if (role(entries[i]) === "user" && !(STEERED_ANSWER.test(text(entries[i].message?.content)) && !idOf(entries[i]))) return i;
		if (entries[i].type !== "custom_message") continue;
		const previous = lastIndex(entries, (entry) => entry.type === "message", i);
		if (previous >= 0 && role(entries[previous]) !== "assistant") continue;
		const wake = lastIndex(entries, isWake, i + 1);
		return wake > previous ? wake : i;
	}
	return -1;
}

const startsFork = (part: Part, name: string) =>
	FORK_TOOLS.includes(part.name ?? "")
		? part.arguments?.name === name
		: part.name === "codemode" && new RegExp(`\\btools\\.(?:${FORK_TOOLS.join("|")})\\s*\\(\\s*\\{[^}]*?\\bname["']?\\s*:\\s*["']${name}["']`).test(String(part.arguments?.code ?? ""));

/** The index of the user message whose turn started a fork that the wake at `entries[wake]` reports, or -1. */
function forkAsker(entries: readonly Entry[], wake: number, depth = 0): number {
	const { details, content } = entries[wake];
	const names = details?.forks?.length ? details.forks.map((fork) => fork.name ?? "") : [...text(content).matchAll(/\[fork ([a-z0-9-]+)/g)].map((match) => match[1]);
	for (let i = wake - 1; i >= 0; i--) {
		const parts = role(entries[i]) === "assistant" ? entries[i].message?.content : undefined;
		if (!Array.isArray(parts) || !parts.some((part: Part) => part?.type === "toolCall" && names.some((name) => name && startsFork(part, name)))) continue;
		const origin = turnStart(entries, i);
		if (role(entries[origin]) === "user") return origin;
		return origin >= 0 && depth < MAX_WAKE_DEPTH ? forkAsker(entries, origin, depth + 1) : -1;
	}
	return -1;
}

const hasText = (entry: Entry) => role(entry) === "assistant" && text(entry.message?.content).trim() !== "";

/** The index of the user message a reply at `entries[end]` that starts with `first` answers, or -1. A default quote counts only on a turn's first text reply. */
function target(entries: readonly Entry[], end: number, first: string): number {
	const chosen = QUOTE_START.exec(first)?.[2];
	if (chosen !== undefined) {
		const id = /^\s*#u(\d+)\b/.exec(chosen)?.[1];
		if (id) return lastIndex(entries, (entry) => idOf(entry) === id, end);
		if (/^\s*#u?\d*\s*$/.test(chosen)) return -1;
		const needle = normal(chosen).replace(/\.\.\.$/, "").trimEnd().toLowerCase();
		return needle ? lastIndex(entries, (entry) => role(entry) === "user" && normal(text(entry.message?.content)).toLowerCase().includes(needle), end) : -1;
	}
	const start = turnStart(entries, end - 1);
	if (start < 0 || entries.slice(start + 1, end).some(hasText)) return -1;
	return role(entries[start]) === "user" ? start : forkAsker(entries, start);
}

/** The quote for a reply that follows `entries` and starts with `first`. A default quote skips a user message an earlier reply already quoted. */
export function quoteFor(entries: readonly Entry[], first = ""): string | undefined {
	const asked = target(entries, entries.length, first);
	if (asked < 0) return undefined;
	const quoted = !QUOTE_START.test(first) && entries.some((entry, i) => i > asked && hasText(entry) && target(entries, i, firstText(entry.message?.content) ?? "") === asked);
	return quoted ? undefined : quoteOf(entries[asked]);
}

function firstText(content: unknown): string | undefined {
	if (!Array.isArray(content)) return undefined;
	return content.find((part) => part?.type === "text" && part.text.trim())?.text.trim();
}

const FENCE_SPLIT = /(^ {0,3}```[^\n]*$[\s\S]*?(?:^ {0,3}```[ \t]*$|(?![\s\S])))/m;

const withoutLeadingQuote = (markdown: string) => markdown.replace(new RegExp(`${LEAD}(?:>.*(?:\n|$))+(?:[ \t]*\n)?`, "u"), "$1");

/** Renders each finished `> #uN` line outside code fences as the quote of user message N, and drops one naming no message. */
function midQuoted(markdown: string, entries: () => readonly Entry[], isStreaming: boolean): string {
	const line = isStreaming ? /^ {0,3}> ?#u(\d+)[ \t]*\n/gm : /^ {0,3}> ?#u(\d+)[ \t]*(?:\n|$)/gm;
	return markdown
		.split(FENCE_SPLIT)
		.map((part, i) =>
			i % 2
				? part
				: part.replace(line, (_line, id) => {
						const quote = quoteFor(entries(), `> #u${id}`);
						return quote ? `> ${quote}\n` : "";
					}),
		)
		.join("");
}

const MARKER_WITH_TEXT = /^( {0,3}(?:\p{Extended_Pictographic}[^\s>]*[ \t]*)?)> ?#u(\d+)[ \t]+(?=\S)/gmu;

/** Puts the text after a `> #uN` marker on a line of its own, so the answer is not part of the quote. */
const markerAlone = (markdown: string) => markdown.split(FENCE_SPLIT).map((part, i) => (i % 2 ? part : part.replace(MARKER_WITH_TEXT, "$1> #u$2\n\n"))).join("");

/** Removes `#uN` ids, with their brackets or parentheses, outside code. */
const withoutIds = (markdown: string) =>
	markdown
		.split(FENCE_SPLIT)
		.map((part, i) =>
			i % 2
				? part
				: part
						.split(/(`+[^`\n]*`+)/)
						.map((piece, j) => (j % 2 ? piece : piece.replace(/[ \t]*[([]#u\d+[)\]]|[ \t]*#u\d+\b/g, "")))
						.join(""),
		)
		.join("");

/** The reply text with its markers expanded and other ids hidden. */
function shownBody(markdown: string, isFirst: boolean, entries: () => readonly Entry[], isStreaming: boolean): string {
	const aligned = markerAlone(markdown);
	return withoutIds(midQuoted(isFirst ? withoutLeadingQuote(aligned) : aligned, entries, isStreaming));
}

type Head = { first?: string; quote?: string };

/** Ends each typed user message with the next id, such as `[#u7]`. A prompt template command gets no id. */
function tagMessages(pi: ExtensionAPI) {
	let lastId = 0;
	pi.on("session_start", () => {
		lastId = 0;
	});
	pi.on("input", (event, ctx) => {
		if (event.source !== "interactive" || /^\/(?!skill:)/.test(event.text)) return;
		const entries = (ctx.sessionManager ? branchOf(ctx.sessionManager) : []) as readonly Entry[];
		for (const entry of entries) lastId = Math.max(lastId, Number(idOf(entry) ?? 0));
		lastId += 1;
		return { action: "transform", text: `${event.text}\n\n[#u${lastId}]` };
	});
}

export default function (pi: ExtensionAPI) {
	tagMessages(pi);
	showQuotes(pi);
}

function showQuotes(pi: ExtensionAPI) {
	let session: ExtensionContext["sessionManager"] | undefined;
	const branch = () => (session ? branchOf(session) : []) as readonly Entry[];
	let streaming: { entries: readonly Entry[]; quotes: Map<string, string | undefined>; first?: string } | undefined;
	const streamedQuote = (markdown: string) => {
		if (!streaming) return undefined;
		const key = QUOTE_START.exec(markdown)?.[0] ?? "";
		if (!streaming.quotes.has(key)) streaming.quotes.set(key, quoteFor(streaming.entries, key));
		return streaming.quotes.get(key);
	};
	const byText = new Map<string, string | undefined>();
	const byId = new Map<string, Head>();

	const remember = (ctx: ExtensionContext) => {
		session = ctx.sessionManager;
	};
	pi.on("session_start", (_event, ctx) => remember(ctx));
	pi.on("message_start", (event, ctx) => {
		remember(ctx);
		if (event.message.role !== "assistant") return;
		streaming = { entries: branch(), quotes: new Map() };
	});
	pi.on("message_update", (event) => {
		if (streaming && event.message.role === "assistant") streaming.first = firstText(event.message.content);
	});
	pi.on("message_end", (event, ctx) => {
		remember(ctx);
		if (event.message.role !== "assistant") return;
		const key = firstText(event.message.content);
		if (key) byText.set(key, quoteFor(branch(), key));
		streaming = undefined;
	});

	const headFor = (messageId: string): Head => {
		const cached = byId.get(messageId);
		if (cached) return cached;
		const entries = branch();
		const index = entries.findIndex((entry) => entry.id === messageId);
		const head = index < 0 ? {} : { first: firstText(entries[index].message?.content), quote: quoteFor(entries.slice(0, index), firstText(entries[index].message?.content)) };
		byId.set(messageId, head);
		return head;
	};

	const headOf = (markdown: string, isStreaming: boolean, messageId?: string): { isFirst: boolean; quote?: string } => {
		if (messageId) {
			const { first, quote } = headFor(messageId);
			return { isFirst: first === markdown.trim(), quote };
		}
		if (isStreaming) return { isFirst: !streaming?.first || streaming.first === markdown.trim(), quote: streamedQuote(markdown) };
		return { isFirst: byText.has(markdown.trim()), quote: byText.get(markdown.trim()) };
	};

	pi.registerMarkdownTransformer(
		(markdown, { isStreaming, messageId, messageType }) => {
			if (messageType === "user") return markdown.replace(ID_TAG, "");
			const { isFirst, quote } = headOf(markdown, isStreaming, messageId);
			const body = shownBody(markdown, isFirst, () => streaming?.entries ?? branch(), isStreaming);
			return isFirst && quote ? `> ${quote}\n\n${body}` : body;
		},
		{ messageTypes: ["assistant", "user"] },
	);
}
