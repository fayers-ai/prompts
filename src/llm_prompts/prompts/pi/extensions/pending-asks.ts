// Pins the questions awaiting the user in a widget above the editor, so messages need not restate them, resolves them when the user answers an ask_user call that names them, and restores the restate rule in a headless session. At the pending-ask cap (asks.max_pending, afk.max_pending_asks while AFK) an add is refused, except an add with a PR.
// Tools: asks (params: options)
// Commands: /answer [<id> [<text>]] (with no id, steps through every open ask and sends the answers as one message)
// Keys: ctrl+shift+a (the same as /answer with no id)
// Env: PI_CONTEXT_HEADLESS (1 marks a session with a UI, such as an rpc client no user watches, as headless)
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { askEvent, listAsks as listAskEvents, openAsks as openAskEvents, type Ask, type AskEvent, type AskOption as Option } from "./core/asks.js";
import { branchOf } from "./pi-context/branch.ts";
import { isHeadless } from "./pi-context/headless/mode.ts";
import { maxPendingAsks } from "./pi-context/forks/settings.ts";
import { DOT, PANEL_SET_EVENT, panel } from "./pi-context/panel.ts";
import { recordMainTools } from "./pi-context/registry.ts";
import { sendOrHold } from "./pi-context/pause/index.ts";

const ENTRY_TYPE = "pending-asks";
const WIDGET_KEY = "pending-asks";
const RULE_TYPE = "pending-asks-rule";
const REMIND_TYPE = "pending-asks-remind";
const PR_TYPE = "pending-asks-pr";
const PR_TIMEOUT_MS = 10_000;
const REMIND_TURNS = 5;
const ANSWER_SHORTCUT = "ctrl+shift+a";
const ASK_USER_TOOL = "ask_user";
const RESTATE_RULE = `Where something awaits the user's decision, MUST restate EVERY pending ask in full in each message until it is answered. MUST NOT back-reference them ("the two from earlier", "the previous proposal").`;

type AskEntry = { type: string; customType?: string; message?: { role?: string }; data?: { action?: "add" | "resolve"; id?: string; text?: string; options?: Option[]; pr?: string; review?: boolean } };
const OWN_ANSWER = "Type my own answer";
const MORE_INFO = "More info";
const SKIP = "Skip";
const MIN_OPTIONS = 2;
const ASKS_PARAMETERS = Type.Object({
	action: Type.Union([Type.Literal("add"), Type.Literal("resolve")]),
	text: Type.Optional(Type.String()),
	options: Type.Optional(
		Type.Array(Type.Object({ title: Type.String(), description: Type.Optional(Type.String()) }), {
			description: `${MIN_OPTIONS} or more choices the user picks from when answering, recommended first. Required with add, not allowed with resolve. The user can always type a free-text answer`,
		}),
	),
	id: Type.Optional(Type.String({ description: "The ask to resolve. Not allowed with add" })),
	pr: Type.Optional(Type.String({ description: "The PR the ask is about, as owner/repo#N or its GitHub URL. Only for add. One open ask per PR. The ask resolves once the PR merges, closes or goes back to draft, and is flagged on new comments or reviews. Refused while the PR has unresolved review threads, unless review is true" })),
	review: Type.Optional(Type.Boolean({ description: "True where the ask is for the user to review the PR. Only for add, with pr. Such an ask may be pinned while the PR has unresolved review threads. Leave it out where the ask waits on a merge decision" })),
});

const askEvents = (entries: AskEntry[]): AskEvent[] => entries.flatMap((entry) => (entry.type === "custom" && entry.customType === ENTRY_TYPE && entry.data ? [entry.data as AskEvent] : []));

/** The asks added and not yet resolved on the branch, oldest first. */
export const openAsks = (entries: AskEntry[]): Ask[] => openAskEvents(askEvents(entries));

/** The open asks of the branch, one per line, as the bare word `asks` shows them. */
export const listAsks = (entries: AskEntry[]): string => listAskEvents(askEvents(entries));

type AskContext = Pick<ExtensionContext, "hasUI" | "ui" | "sessionManager">;
const branchEntries = (ctx: Pick<ExtensionContext, "sessionManager">) => branchOf(ctx.sessionManager) as unknown as AskEntry[];

let lastCtx: AskContext | undefined;

/** Sets the widget again after every tool result and every other panel's refresh too: pi stacks widgets in the order each was last set, so this keeps the asks next to the editor, below the widgets other tools set. */
const refresh = (ctx: AskContext) => {
	if (!ctx.hasUI) return;
	lastCtx = ctx;
	const asks = openAsks(branchEntries(ctx));
	ctx.ui.setWidget(
		WIDGET_KEY,
		asks.length
			? panel((theme) => ({
					title: "Pending asks",
					meta: `${asks.length}${DOT}/answer`,
					rows: asks.map((ask) => ({ label: theme.fg("accent", ask.id), markdown: true, text: ask.options ? `${ask.text} [${ask.options.map((option) => option.title).join(" / ")}]` : ask.text })),
				}))
			: undefined,
	);
};

const resolveAsk = (pi: Pick<ExtensionAPI, "appendEntry">, ctx: AskContext, id: string) => {
	pi.appendEntry(ENTRY_TYPE, { action: "resolve", id });
	refresh(ctx);
};

/** The reminder of the open asks: once after a compaction on a branch that has used asks, as its summary may name asks resolved since, else once this prompt is at least `REMIND_TURNS` user turns after the last reminder or the oldest open ask. */
function reminder(entries: AskEntry[]): string | undefined {
	const asks = openAsks(entries);
	const reminded = entries.map((entry) => entry.customType === REMIND_TYPE).lastIndexOf(true);
	if (askEvents(entries).length && entries.map((entry) => entry.type === "compaction").lastIndexOf(true) > reminded)
		return asks.length
			? `[asks] after compaction, the open asks are: ${asks.map((ask) => ask.id).join(", ")}. Any other ask the summary names is resolved.`
			: "[asks] after compaction, no asks are open. Any ask the summary names is resolved.";
	if (!asks.length) return undefined;
	const since = entries
		.map((entry) => entry.customType === REMIND_TYPE || (entry.customType === ENTRY_TYPE && entry.data?.action === "add" && entry.data.id === asks[0].id))
		.lastIndexOf(true);
	const turns = entries.slice(since + 1).filter((entry) => entry.type === "message" && entry.message?.role === "user").length + 1;
	if (turns < REMIND_TURNS) return undefined;
	return `[asks] still open: ${asks.map((ask) => ask.id).join(", ")}. Resolve any you have answered, re-ask through ask_user any that block work, naming each id, and leave the rest.`;
}

/** The user's answer to one ask: an option's title or typed text, `skip` to leave it open, or `cancel` where the user dismissed the dialog. */
async function promptAsk(pi: ExtensionAPI, ui: AskContext["ui"], ask: Ask, title: string): Promise<{ reply: string } | "skip" | "cancel"> {
	const choices = (ask.options ?? []).map((option) => (option.description ? `${option.title} - ${option.description}` : option.title));
	const picked = await ui.select(title, [...choices, OWN_ANSWER, MORE_INFO, SKIP]);
	if (picked === undefined) return "cancel";
	if (picked === SKIP) return "skip";
	if (picked === MORE_INFO) {
		const question = ((await ui.editor(`Question about ${ask.id}`)) ?? "").trim();
		if (question) pi.sendUserMessage(`Question about ${ask.id} (still open): ${question}`, { deliverAs: "steer" });
		return "skip";
	}
	const reply = ask.options?.[choices.indexOf(picked)]?.title ?? ((await ui.editor(title)) ?? "").trim();
	return reply ? { reply } : "cancel";
}

/** One `<id>: <reply>` entry per answered ask, under an `Answers:` line, with a multiline reply's later lines indented. */
const formatAnswers = (pairs: [string, string][]): string => ["Answers:", ...pairs.map(([id, reply]) => `${id}: ${reply.replaceAll("\n", "\n  ")}`)].join("\n");

async function answer(pi: ExtensionAPI, ctx: AskContext, args: string): Promise<void> {
	const asks = openAsks(branchEntries(ctx));
	if (!asks.length) return ctx.ui.notify("no pending asks", "info");
	const [, id = "", given = ""] = args.trim().match(/^(\S*)\s*([\s\S]*)$/) ?? [];
	if (id) {
		const ask = asks.find((open) => open.id === id);
		if (!ask) return ctx.ui.notify(`unknown ask "${id}"`, "error");
		const answered = given ? { reply: given } : await promptAsk(pi, ctx.ui, ask, `Answer to ${ask.id}: ${ask.text}`);
		if (typeof answered === "string") return;
		resolveAsk(pi, ctx, ask.id);
		return pi.sendUserMessage(`Answer to ${ask.id}: ${answered.reply}`, { deliverAs: "steer" });
	}
	const pairs: [string, string][] = [];
	for (const [index, ask] of asks.entries()) {
		const answered = await promptAsk(pi, ctx.ui, ask, `${ask.id} (${index + 1}/${asks.length}): ${ask.text}`);
		if (answered === "cancel") break;
		if (answered !== "skip") pairs.push([ask.id, answered.reply]);
	}
	if (!pairs.length) return;
	for (const [answeredId] of pairs) resolveAsk(pi, ctx, answeredId);
	pi.sendUserMessage(formatAnswers(pairs), { deliverAs: "steer" });
}

/** The event an asks tool call appends, as `askEvent` builds it, where an add has `MIN_OPTIONS` or more options. */
const askToolEvent = async (ctx: AskContext, params: AskEvent) => {
	if (params.action === "add" && (params.options?.length ?? 0) < MIN_OPTIONS) throw new Error(`asks add needs ${MIN_OPTIONS}+ options, recommended first`);
	const events = askEvents(branchEntries(ctx));
	if (params.action === "add") {
		const cap = maxPendingAsks(undefined, ctx.sessionManager.getSessionId?.());
		if (!params.pr && openAskEvents(events).length >= cap) throw new Error(`${cap} asks already wait on the user, the most at once. Hold this ask until the user answers one. Else keep the choice parked and put it in your notification and final reply.`);
	}
	const result = askEvent(events, params);
	if (params.action === "add" && result.event?.pr && !result.event.review) await assertThreadsResolved(result.event.pr);
	return result;
};

let askQueue: Promise<unknown> = Promise.resolve();
/** Runs asks calls one at a time, so each reads the events the one before appended. */
const queueAsk = (pi: ExtensionAPI, ctx: AskContext, params: AskEvent): Promise<string> => {
	const turn = askQueue.then(async () => {
		const { event, confirmation } = await askToolEvent(ctx, params);
		if (event) pi.appendEntry(ENTRY_TYPE, event);
		return confirmation;
	});
	askQueue = turn.catch(() => undefined);
	return turn;
};

type AskUserInput = { question?: string; context?: string; questions?: { question?: string }[] };

/** The ids of the asks whose id an ask_user call's question or context names as a whole word. */
const namedAsks = (asks: Ask[], input: AskUserInput): string[] => {
	const words = new Set([input.question, input.context, ...(input.questions ?? []).map((q) => q.question)].join(" ").split(/\W+/));
	return asks.flatMap((ask) => (words.has(ask.id) ? [ask.id] : []));
};

type PrState = { state: string; isDraft: boolean; comments: unknown[]; reviews: { id?: string; author?: { login?: string } }[] };

/** Reviews by a person, not a bot such as Copilot. The user often authors the PR through the same account. Skips the ids in `agentReviews`. */
const humanReviews = (state: PrState, agentReviews: Set<string> = new Set()) =>
	state.reviews.filter((review) => review.author?.login && !/\[bot\]$|^copilot/i.test(review.author.login) && !(review.id && agentReviews.has(review.id))).length;
const execFileAsync = promisify(execFile);

async function readPr(pr: string): Promise<PrState | undefined> {
	const [repo, number] = pr.split("#");
	try {
		const { stdout } = await execFileAsync("gh", ["pr", "view", number, "-R", repo, "--json", "state,isDraft,comments,reviews"], { timeout: PR_TIMEOUT_MS });
		return JSON.parse(stdout) as PrState;
	} catch {
		return undefined;
	}
}

const THREADS_QUERY = "query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) { pullRequest(number: $number) { reviewThreads(first: 100) { nodes { isResolved comments(first: 1) { nodes { url } } } } } } }";

/** The urls of the PR's unresolved review threads. Throws where the threads cannot be read. */
async function unresolvedThreads(pr: string): Promise<string[]> {
	const [repo, number] = pr.split("#");
	const [owner, name] = repo.split("/");
	let nodes: { isResolved: boolean; comments: { nodes: { url: string }[] } }[];
	try {
		const { stdout } = await execFileAsync("gh", ["api", "graphql", "-f", `query=${THREADS_QUERY}`, "-F", `owner=${owner}`, "-F", `name=${name}`, "-F", `number=${number}`], { timeout: PR_TIMEOUT_MS });
		nodes = JSON.parse(stdout).data.repository.pullRequest.reviewThreads.nodes;
	} catch (error) {
		throw new Error(`unreadable review threads (${error instanceof Error ? error.message : error})`);
	}
	return nodes.filter((node) => !node.isResolved).map((node) => node.comments.nodes[0]?.url ?? "unknown");
}

const REVIEWS_QUERY = "query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) { pullRequest(number: $number) { reviews(last: 100) { nodes { id body comments(first: 100) { nodes { body } } } } } } }";
const LLM_PREFIX = "[LLM] ";

/** The ids of the PR's reviews an agent wrote: a body starting with "[LLM] ", or an empty body with comments that all start with it. A thread reply is recorded as such a review. Empty where the reviews cannot be read. */
async function agentReviewIds(pr: string): Promise<Set<string>> {
	const [repo, number] = pr.split("#");
	const [owner, name] = repo.split("/");
	try {
		const { stdout } = await execFileAsync("gh", ["api", "graphql", "-f", `query=${REVIEWS_QUERY}`, "-F", `owner=${owner}`, "-F", `name=${name}`, "-F", `number=${number}`], { timeout: PR_TIMEOUT_MS });
		const nodes: { id: string; body?: string; comments?: { nodes: { body?: string }[] } }[] = JSON.parse(stdout).data.repository.pullRequest.reviews?.nodes ?? [];
		return new Set(
			nodes
				.filter((node) => {
					const body = (node.body ?? "").trim();
					const comments = node.comments?.nodes ?? [];
					return body.startsWith(LLM_PREFIX) || (!body && comments.length > 0 && comments.every((comment) => (comment.body ?? "").startsWith(LLM_PREFIX)));
				})
				.map((node) => node.id),
		);
	} catch {
		return new Set();
	}
}

/** Throws where the PR has an unresolved review thread, or its threads cannot be read. */
async function assertThreadsResolved(pr: string): Promise<void> {
	const urls = await unresolvedThreads(pr);
	if (urls.length) throw new Error(`unresolved review threads: ${urls.join(", ")}. Address them before asking the user to review`);
}

/** Resolves the open asks whose PR merged, closed or went back to draft after being seen ready, and a review ask once a person reviews the PR, and flags those whose PR got new comments or reviews since the last read. */
async function checkPrs(pi: Pick<ExtensionAPI, "appendEntry">, ctx: AskContext, seen: Map<string, number>, wasReady: Set<string>, flagged: Set<string>): Promise<string[]> {
	const notes: string[] = [];
	for (const ask of openAsks(branchEntries(ctx))) {
		const state = ask.pr ? await readPr(ask.pr) : undefined;
		if (!ask.pr || !state) continue;
		const why = state.state === "MERGED" ? "merged" : state.state === "CLOSED" ? "closed" : state.isDraft && wasReady.has(ask.id) ? "went back to draft" : undefined;
		if (why) {
			resolveAsk(pi, ctx, ask.id);
			notes.push(`[asks] resolved ${ask.id}: PR ${ask.pr} ${why}`);
			continue;
		}
		if (!state.isDraft) wasReady.add(ask.id);
		const count = state.comments.length + state.reviews.length;
		const before = seen.get(ask.id);
		if (before !== undefined && count > before) notes.push(`[asks] ${ask.id}: PR ${ask.pr} has new comments or reviews, check the ask still stands`);
		seen.set(ask.id, count);
		if (ask.review) {
			const seenHumans = seen.get(`${ask.id} humans`);
			let humans = humanReviews(state);
			if (humans > (seenHumans ?? 0)) humans = humanReviews(state, await agentReviewIds(ask.pr));
			seen.set(`${ask.id} humans`, humans);
			if (seenHumans !== undefined && humans > seenHumans) {
				resolveAsk(pi, ctx, ask.id);
				notes.push(`[asks] resolved ${ask.id}: PR ${ask.pr} was reviewed`);
			}
			continue;
		}
		const fresh = (await unresolvedThreads(ask.pr).catch(() => [])).filter((url) => !flagged.has(`${ask.id} ${url}`));
		for (const url of fresh) flagged.add(`${ask.id} ${url}`);
		if (fresh.length) notes.push(`[asks] ${ask.id}: PR ${ask.pr} has unresolved review threads: ${fresh.join(", ")}. Address them, the ask cannot stand until then`);
	}
	return notes;
}

function remindMessage(ctx: ExtensionContext) {
	const content = reminder(branchEntries(ctx));
	return content ? { customType: REMIND_TYPE, content, display: false } : undefined;
}

function sendReminder(pi: Pick<ExtensionAPI, "sendMessage">, ctx: ExtensionContext) {
	const message = remindMessage(ctx);
	if (message) sendOrHold(pi, message, { deliverAs: "steer" });
}

export default function (pi: ExtensionAPI) {
	pi.events.on(PANEL_SET_EVENT, () => lastCtx && refresh(lastCtx));
	pi.on("session_start", (_event, ctx) => refresh(ctx));
	pi.on("session_tree", (_event, ctx) => refresh(ctx));

	const namedByAskUser = new Map<string, string[]>();
	pi.on("tool_call", (event, ctx) => {
		if (event.toolName === ASK_USER_TOOL) namedByAskUser.set(event.toolCallId, namedAsks(openAsks(branchEntries(ctx)), event.input as AskUserInput));
	});

	pi.on("tool_result", (event, ctx) => {
		const answered = namedByAskUser.get(event.toolCallId);
		namedByAskUser.delete(event.toolCallId);
		if (answered && !event.isError && !(event.details as { cancelled?: boolean } | undefined)?.cancelled) {
			for (const { id } of openAsks(branchEntries(ctx))) if (answered.includes(id)) resolveAsk(pi, ctx, id);
		}
		refresh(ctx);
	});

	pi.on("session_compact", (_event, ctx) => sendReminder(pi, ctx));

	pi.on("before_agent_start", (_event, ctx) => {
		const message = remindMessage(ctx);
		if (message) return { message };
	});

	const seenActivity = new Map<string, number>();
	const seenReady = new Set<string>();
	const flaggedThreads = new Set<string>();
	pi.on("before_agent_start", async (_event, ctx) => {
		const notes = await checkPrs(pi, ctx, seenActivity, seenReady, flaggedThreads);
		if (notes.length) return { message: { customType: PR_TYPE, content: notes.join("\n"), display: false } };
	});

	pi.on("before_agent_start", (_event, ctx) => {
		if (!isHeadless(ctx) || branchEntries(ctx).some((entry) => entry.customType === RULE_TYPE)) return undefined;
		return { message: { customType: RULE_TYPE, content: `${RESTATE_RULE} This overrides any rule against restating pinned asks.`, display: false } };
	});

	pi.registerTool({
		name: "asks",
		label: "Asks",
		description: "Pin an action or decision only the user can take (add, which returns its id), or remove it by that id once answered (resolve). Pinned asks show above the editor. An answered ask_user call resolves the asks whose id its question or context names.",
		parameters: ASKS_PARAMETERS,
		async execute(toolCallId, params, _signal, _onUpdate, ctx) {
			recordMainTools(ctx, toolCallId);
			const confirmation = await queueAsk(pi, ctx, params);
			refresh(ctx);
			return { content: [{ type: "text" as const, text: confirmation }], details: {} };
		},
	});

	pi.registerCommand("answer", {
		description: "Answer the pending asks, or one ask: /answer [<id> [<text>]]",
		handler: (args, ctx) => answer(pi, ctx, args),
	});

	pi.registerShortcut(ANSWER_SHORTCUT, {
		description: "Answer the pending asks",
		handler: (ctx) => answer(pi, ctx, ""),
	});
}
