// Shows a one-line `>` quote of a user message on the first assistant text after it, and hides a quote the model wrote atop a message. Display only: the session and model context are unchanged.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const MAX_QUOTE_CHARS = 80;

type Entry = { type: string; id?: string; message?: { role: string; content?: unknown } };

function text(content: unknown): string {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content.map((part) => (part?.type === "text" ? part.text : "")).join(" ");
}

function oneLine(raw: string): string {
	const line = raw.replace(/\s+/g, " ").trim();
	return line.length > MAX_QUOTE_CHARS ? `${line.slice(0, MAX_QUOTE_CHARS - 3).trimEnd()}...` : line;
}

/** The quote for a reply that follows `entries`: the latest user message, unless an assistant text already followed it. */
export function quoteAfter(entries: Entry[]): string | undefined {
	for (let i = entries.length - 1; i >= 0; i--) {
		const message = entries[i].type === "message" ? entries[i].message : undefined;
		if (message?.role === "assistant" && text(message.content).trim()) return undefined;
		if (message?.role === "user") return oneLine(text(message.content)) || undefined;
	}
	return undefined;
}

function firstText(content: unknown): string | undefined {
	if (!Array.isArray(content)) return undefined;
	return content.find((part) => part?.type === "text" && part.text.trim())?.text.trim();
}

const withoutLeadingQuote = (markdown: string) => markdown.replace(/^\s*(?:>.*(?:\n|$))+(?:[ \t]*\n)?/, "");

type Head = { first?: string; quote?: string };

export default function (pi: ExtensionAPI) {
	let session: ExtensionContext["sessionManager"] | undefined;
	const branch = () => (session?.getBranch() ?? []) as Entry[];
	let streaming: string | undefined;
	const byText = new Map<string, string | undefined>();
	const byId = new Map<string, Head>();

	const remember = (ctx: ExtensionContext) => {
		session = ctx.sessionManager;
	};
	pi.on("session_start", (_event, ctx) => remember(ctx));
	pi.on("message_start", (event, ctx) => {
		remember(ctx);
		if (event.message.role === "assistant") streaming = quoteAfter(branch());
	});
	pi.on("message_end", (event, ctx) => {
		remember(ctx);
		if (event.message.role !== "assistant") return;
		const key = firstText(event.message.content);
		if (key) byText.set(key, quoteAfter(branch()));
		streaming = undefined;
	});

	const headFor = (messageId: string): Head => {
		const cached = byId.get(messageId);
		if (cached) return cached;
		const entries = branch();
		const index = entries.findIndex((entry) => entry.id === messageId);
		const head = index < 0 ? {} : { first: firstText(entries[index].message?.content), quote: quoteAfter(entries.slice(0, index)) };
		byId.set(messageId, head);
		return head;
	};

	const headOf = (markdown: string, isStreaming: boolean, messageId?: string): { isFirst: boolean; quote?: string } => {
		if (messageId) {
			const { first, quote } = headFor(messageId);
			return { isFirst: first === markdown.trim(), quote };
		}
		if (isStreaming) return { isFirst: true, quote: streaming };
		return { isFirst: byText.has(markdown.trim()), quote: byText.get(markdown.trim()) };
	};

	pi.registerMarkdownTransformer(
		(markdown, { isStreaming, messageId }) => {
			const { isFirst, quote } = headOf(markdown, isStreaming, messageId);
			if (!isFirst) return markdown;
			const body = withoutLeadingQuote(markdown);
			return quote ? `> ${quote}\n\n${body}` : body;
		},
		{ messageTypes: ["assistant"] },
	);
}
