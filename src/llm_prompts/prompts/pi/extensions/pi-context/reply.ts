// Adds the reply tool a delegate ends its work with, and nudges a delegate that stops without calling it up to MAX_NUDGES times per prompt, unless its own forks are live. Every session declares the tool, so a warm fork keeps the lead's tools and prompt cache.
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type, type Static } from "typebox";
import { textOf } from "../core/value/index.js";
import { MAX_BODY_CHARS, OUTCOME_CODES, parseOutcome } from "./outcome.ts";
import { recordMainTools, registryOf } from "./registry.ts";

const replyParameters = Type.Object({
	outcome: Type.Union([Type.Literal("done"), Type.Literal("found-it"), Type.Literal("blocked-on-user"), Type.Literal("failed")]),
	ref: Type.String({ description: "Where the result is: a PR URL, commit, lasting file or result ref. Never a file under your temp dir (pi-tmp-*), as it is removed when you end. Empty when there is none" }),
	notify: Type.Optional(Type.Boolean({ description: "Wake the lead even when the outcome is done" })),
	verdict: Type.Optional(Type.Union([Type.Literal("CLEAN"), Type.Literal("FINDINGS")], { description: "A review's verdict" })),
	findings: Type.Optional(Type.Array(Type.Object({ severity: Type.String(), location: Type.String({ description: "file:line" }), text: Type.String() }), { description: "Each finding, one per item. The lead sees them whole" })),
	asks: Type.Optional(Type.Array(Type.Union([Type.String(), Type.Object({ text: Type.String(), audience: Type.Union([Type.Literal("user"), Type.Literal("lead")], { description: "user: only the user can answer, such as tier-human PR approval, a secret or a production step. It is pinned for the user. lead: the lead can settle it, and it is never pinned" }) })]), { description: "Questions. A plain string is a user ask. Settle a reversible local choice yourself, and send a lead ask only where the lead must decide" })),
	denied: Type.Optional(Type.Array(Type.String(), { description: "The verbatim reason of each permission denial" })),
	text: Type.Optional(Type.String({ description: `A short summary. The lead sees only its first ${MAX_BODY_CHARS} characters, so put the verdict and findings in their own fields, not here` })),
});

export type Reply = Static<typeof replyParameters>;

const oneLine = (text: string) => text.replace(/\s*\n\s*/g, " ");

/** The reply as text in the OUTCOME format: the OUTCOME line, the verdict, one line per finding, ask and denial, then the report. */
export const replyText = ({ outcome, ref, notify, verdict, findings = [], asks = [], denied = [], text }: Reply): string =>
	[
		`OUTCOME ${outcome}${notify ? " notify" : ""} ref:${ref}`,
		verdict && `Verdict: ${verdict}`,
		...findings.map(({ severity, location, text }) => `- ${severity} ${location}: ${oneLine(text)}`),
		...asks.map((ask) => (typeof ask === "string" || ask.audience === "user" ? `ASK: ${oneLine(typeof ask === "string" ? ask : ask.text)}` : `LEAD-ASK: ${oneLine(ask.text)}`)),
		...denied.map((reason) => `DENIED: "${oneLine(reason)}"`),
		text,
	].filter(Boolean).join("\n");

const errorResult = (text: string) => ({ content: [{ type: "text" as const, text }], details: {}, isError: true });

/** Drops a leading "Verdict: " from the verdict, so a caller that copies the OUTCOME format still passes the schema. */
const stripVerdictPrefix = (args: unknown): Reply => {
	const reply = args as Reply;
	return typeof reply?.verdict === "string" ? { ...reply, verdict: reply.verdict.replace(/^\s*verdict:\s*/i, "") as Reply["verdict"] } : reply;
};

const replyTool = defineTool({
	name: "reply",
	label: "Reply",
	description: "Delegates only: end your work and report to the lead.",
	parameters: replyParameters,
	prepareArguments: stripVerdictPrefix,
	async execute() {
		return errorResult("Only a delegate uses reply. Answer in text.");
	},
});

const MAX_NUDGES = 3;

type Block = { type: string; text?: string };

/** Registers reply: a delegate's call made alone ends its turn, and any other call returns an error result. A reply is refused while the delegate has live forks or cold workers waiting on a stub. A delegate whose last text holds a valid OUTCOME line, or that has live forks, is not nudged. */
export function registerReply(pi: ExtensionAPI, delegate: boolean): void {
	if (!delegate) {
		pi.registerTool(replyTool);
		return;
	}
	let replied = false;
	let nudges = 0;
	let callsInMessage = 0;
	let outcomeInText = false;
	pi.registerTool({
		...replyTool,
		async execute(toolCallId, params: Reply, _signal, _onUpdate, ctx) {
			recordMainTools(ctx, toolCallId);
			if (callsInMessage > 1) return errorResult("Call reply alone, in a message with no other tool calls.");
			if (params.verdict === "FINDINGS" && !params.findings?.length) return errorResult("Verdict FINDINGS needs findings. Put each finding in the `findings` field of the reply tool, not in the text.");
			if (params.denied?.some((reason) => reason.includes("This block is not a permission denial") || reason.includes("MUST run the pr-review skill on the current diff before") || /not a permission denial/i.test(reason))) return errorResult("A block that says it is not a permission denial does not go in denied. Follow the remedy the block names, then continue.");
			if (params.ref.includes("pi-tmp-")) return errorResult("The ref is under your temp dir (pi-tmp-*), which is removed when you end. Put the content in text, or use a lasting path, then reply.");
			const members = registryOf().pending().map((run) => run.name);
			if (members.length) return errorResult(`Do not reply yet: ${members.join(", ")} still ${members.length > 1 ? "run" : "runs"}. End your turn and wait for their results, then reply.`);
			return { content: [{ type: "text", text: "reply sent" }], details: params, terminate: true };
		},
	});
	pi.on("message_end", ({ message }) => {
		if (message.role !== "assistant") return;
		const content = message.content as Block[];
		callsInMessage = content.filter((block) => block.type === "toolCall").length;
		const text = textOf(content);
		if (text.trim()) outcomeInText = OUTCOME_CODES.includes(parseOutcome(text)?.code ?? "");
	});
	pi.on("tool_result", (event) => {
		if (event.toolName === "reply" && !event.isError) replied = true;
	});
	pi.on("agent_before_settle", (event) => {
		if (replied || outcomeInText || nudges >= MAX_NUDGES || event.outcome !== "completed" || registryOf().pending().length) return;
		nudges++;
		return { entries: [...event.entries, { type: "custom_message", customType: "reply-nudge", content: "Your last message ended your turn without a reply call. If your task is finished, call reply. Otherwise keep working with tool calls, as text alone ends the turn.", display: false }], continue: true };
	});
	pi.on("before_agent_start", () => {
		nudges = 0;
	});
	pi.on("input", () => {
		replied = false;
		nudges = 0;
		outcomeInText = false;
	});
}
