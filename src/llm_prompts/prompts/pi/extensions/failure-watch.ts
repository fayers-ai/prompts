// In maintenance mode, flags each failed tool call of the lead (a bash call by the command that set its exit code, skipping a trailing grep, pgrep, diff or test that found nothing, a guard or hook refusal, and the refine-plan score gate failing by design) and tells it to start an agent to investigate each new class of failure and track it to a fix.
// A failure whose identical call (same tool and input, or for a codemode script its failed nested call) later succeeds is dropped, as a one-off fault such as an MCP timeout or a confirm-then-retry guard.
// A failure no later call of its turn acted on (a successful retry of the same command or target path, a memory write, or an owning call) is marked so, with a MUST to act on it, and stays in each note until then.
// An owning call (one that starts, resumes or steers an agent, as the `fork`, `fork_resume` and `fork_steer` tools do, or a `work` add, link or start) also marks each class its input names covered, so later failures of it need no action.
// Also reminds the lead to run the retrospective skill only at a task end or a compaction, once `fai-hooks retro-count --get` reads 5 or more: on the `work done` result, and once at the settle after a compaction unless it reads the installed skill or a user message loads it with `/skill:retrospective`, or a bash call runs `fai-hooks retro-count --reset`, first.
// Runs the watchers of the registry in core/watcher/: the built-in maintenance watcher (maintenance mode only), frustration watcher and memory watcher (any lead session), the built-in distill watcher, and each custom one from `[[watcher.custom]]` in config.toml. A tool watcher (one with tools and an after watcher) runs as a `pi -p` child with only its MCP tools on each turn its after watcher flagged, and that watcher's findings are held and sent with its findings, or alone when it finds nothing. Sends the delta of each lead user turn to each watcher's cheap model in the background at its settle, one call per model (or per watcher with `isolate`) with its cost split evenly between the watchers it serves, adding the text of each context source a watcher names, and asking an unparsable shared reply again for each watcher alone, shows each watcher's findings over the confidence threshold as a UI notice when they arrive, and sends them at once as a saved session message, which wakes an idle lead for a maintenance finding and waits for the next turn for a memory candidate. It never uses the main model. Keeps each watcher's spend, calls and recent findings in a `watcher-state` session entry, so a reload keeps them. Emits each watcher's share of each call (watcher, model, outcome code, cost, token counts and findings count) on the `maintenance-watcher:call` event, for session-telemetry, and records each call's usage with `pi.appendUsage` for the footer and session totals. Shows each enabled watcher with its state, findings and spend in the `watchers` widget, as a Watchers panel.
// In maintenance mode, a session outside maintenanceDir still runs the maintenance watchers, but appends their findings to pi-context/maintenance-queue.jsonl in the agent dir and sends itself nothing. A maintaining session gets a short note when the queue grows, and the maintenance_queue tool (hidden elsewhere) lists the queue by kind and resolves findings by id.
// Log: maintenance-watcher.log in the agent dir (one JSON line per unparsable watcher reply: time, kind, raw reply capped at 4000 characters)
// Commands: /watcher (each watcher's state, spend and recent findings)
// Keys: ctrl+shift+e (expand or collapse the Watchers panel, collapsed to one line by default)
// Tools: maintenance_queue (list or resolve the queued maintenance findings)
// Config: maintenance and maintenanceDir in pi-context/forks.json (see pi-context/installed.ts)
// Config: maintenanceWatcher, watcherModel (<provider>/<id>) and watcherBudgetUsd (0: no cap), frustrationWatcher, frustrationWatcherModel and frustrationWatcherBudgetUsd, and memoryWatcher, memoryWatcherModel and memoryWatcherBudgetUsd, memoryDistill and memoryDistillBudgetUsd, workWatcher, workWatcherModel, workWatcherBudgetUsd and workWatcherDryRun (default false), agreeabilityWatcher, agreeabilityWatcherModel and agreeabilityWatcherBudgetUsd, yappinessWatcher, yappinessWatcherModel and yappinessWatcherBudgetUsd, yappinessWatcherBlock, watcherExtensions (extension paths a tool watcher's child loads), and watchers (each custom watcher's name, label, flags, scope, trigger, enabled, model, budgetUsd, context, isolate, dryRun, tools, after, task and before), in pi-context/forks.json
// Config: settings.json shellCommandPrefix (with pipefail, a trailing grep or test that found nothing still counts)
// Env: PI_CONTEXT_CHILD (set in a delegate, which runs no watcher. The lead checks each fork turn pi-context sends with only the maintenance and memory watchers, the rest stay lead-only), PI_WATCHER_PI (the command a tool watcher's child runs in place of pi, for tests)
import { sendOrHold } from "./pi-context/pause/index.ts";
import fs from "node:fs";
import path from "node:path";
import type { Message } from "@earendil-works/pi-ai";
import { type ExtensionAPI, type ExtensionContext, getAgentDir } from "@earendil-works/pi-coding-agent";
import { detach } from "./core/detached.js";
import { failureWatch } from "./core/failures/index.js";
import { piChildRunner, toolWatcherKill } from "./core/watch/pi-child.js";
import { toolFollowUp } from "./core/watch/tool-watcher.js";
import { textOf } from "./core/value/index.js";
import { Type } from "typebox";
import { CAP_FAILURE, INVALID_JSON, JSON_AGAIN, MAX_OUTPUT_TOKENS, RECENT_FINDINGS, STATE_ENTRY, WATCHER_EVENT, FORK_TURN_EVENT, FORK_WATCHERS, type Finding, type Watcher, type WatcherState, askGrouped, budgetReached, freshState, groupKey, knownWork, skipsTurn, watcherStatus, watcherState, watcherPanelRows, sourceNotes, savedStates, deltaLine, findingLine, maxCallCost, missingModel, shareOf, watcherNote, watcherFindings, userTurns, watcherMessage, watcherPrompt, watcherRegistry } from "./core/watcher/index.js";
import { DOT, PANEL_SET_EVENT, panel } from "./pi-context/panel.ts";
import { afkActive } from "./pi-context/afk-state.ts";
import { branchOf } from "./pi-context/branch.ts";
import { installedValue, maintenanceOn } from "./pi-context/installed.ts";
import { queueFindings, queuedFindings, queueListing, resolveQueued } from "./pi-context/queue/index.js";
import { expandHome } from "./pi-context/roles.ts";
import "./core/watcher-sources/index.js";
/** Matches the session count at which cline-hooks reminds of a retrospective. */
const RETROSPECTIVE_SESSIONS = 5;
const RETROSPECTIVE_DUE = "Maintenance mode: retrospective due: you MUST run the retrospective skill.";

type Block = { type: string; text?: string };
const QUEUE_PARAMETERS = Type.Object({
	action: Type.Union([Type.Literal("list"), Type.Literal("resolve")]),
	ids: Type.Optional(Type.Array(Type.String(), { description: "The ids to resolve" })),
});

/** The session count since the last retrospective, from `fai-hooks retro-count --get`, or Infinity when it cannot be read. */
async function sessionsSinceRetrospective(pi: ExtensionAPI): Promise<number> {
	try {
		const result = await pi.exec("fai-hooks", ["retro-count", "--get"]);
		const count = Number.parseInt(result.stdout, 10);
		return result.code === 0 && Number.isFinite(count) ? count : Number.POSITIVE_INFINITY;
	} catch {
		return Number.POSITIVE_INFINITY;
	}
}

/** Reminds the lead of a due retrospective at a task end and after a compaction, once five sessions ran since the last one, until it reads the installed skill, a user message loads it with `/skill:retrospective`, or a bash call resets its counter. */
function watchRetrospective(pi: ExtensionAPI) {
	let retrospectiveDue = false;
	let retrospectiveShown = false;
	const retrospectiveSkill = () => path.join(getAgentDir(), "skills", "retrospective", "SKILL.md");
	const remindRetrospective = async (cwd: string) => retrospectiveDue && maintenanceOn(cwd) && (await sessionsSinceRetrospective(pi)) >= RETROSPECTIVE_SESSIONS;

	pi.on("session_compact", () => {
		retrospectiveDue = true;
		retrospectiveShown = false;
	});

	pi.on("message_end", (event) => {
		const { role, content } = event.message as { role: string; content: unknown };
		const text = Array.isArray(content) ? (content as Block[])[0]?.text : content;
		if (role === "user" && String(text).startsWith(`<skill name="retrospective" location="${retrospectiveSkill()}">`)) retrospectiveDue = false;
	});

	pi.on("agent_before_settle", async (event, ctx) => {
		if (retrospectiveShown || !(await remindRetrospective(ctx.cwd))) return undefined;
		retrospectiveShown = true;
		const message = { type: "custom_message" as const, customType: "failure-watch", content: RETROSPECTIVE_DUE, display: false };
		return { entries: [...event.entries, message], continue: true };
	});

	pi.on("tool_result", async (event, ctx) => {
		if (event.isError) return undefined;
		const input = event.input as Record<string, unknown> | undefined;
		if (event.toolName === "read" && path.resolve(ctx.cwd, expandHome(String(input?.path ?? "").replace(/^@/, ""))) === retrospectiveSkill()) retrospectiveDue = false;
		if (event.toolName === "bash" && /\b(?:fai-hooks|cline-hook) retro-count --reset\b/.test(String(input?.command ?? ""))) retrospectiveDue = false;
		if (event.toolName !== "work" || input?.action !== "done") return undefined;
		retrospectiveDue = true;
		if (!(await remindRetrospective(ctx.cwd))) return undefined;
		retrospectiveShown = true;
		return { content: [...(event.content as Block[]), { type: "text", text: RETROSPECTIVE_DUE }] as typeof event.content };
	});
}

/** One watcher call's cost, token counts, findings per watcher and any failure. */
type WatcherCall = { cost: number; inputTokens: number; outputTokens: number; found: Record<string, Finding[]>; failure: string | undefined };
type Model = NonNullable<ReturnType<ExtensionContext["modelRegistry"]["find"]>>;

/** The watchers in the registry, read from pi-context/forks.json on each call. */
const registry = () => watcherRegistry((key) => installedValue(key));

/** Asks the watcher model about one turn for these watchers, asking once more for only the JSON after a reply with no usable JSON. Records each call's usage for the session totals, logs each unusable reply, and returns the summed cost and token counts, each watcher's findings, and any failure. */
async function askWatcher(pi: ExtensionAPI, ctx: ExtensionContext, model: Model, watchers: Watcher[], turn: string, known: string): Promise<WatcherCall> {
	const messages: Message[] = [{ role: "user", content: watcherMessage(turn), timestamp: Date.now() }];
	const usage = { cost: 0, inputTokens: 0, outputTokens: 0 };
	for (let attempt = 0; attempt < 2; attempt++) {
		const answer = await ctx.modelRegistry.streamSimple(model, { systemPrompt: watcherPrompt(watchers) + known, messages }, { maxTokens: MAX_OUTPUT_TOKENS, cacheRetention: "none" }).result();
		if (answer.usage) pi.appendUsage({ kind: "watcher", provider: model.provider, model: model.id, usage: answer.usage, note: watchers.map(({ name }) => name).join(", ") });
		usage.cost += answer.usage?.cost?.total ?? 0;
		usage.inputTokens += answer.usage?.input ?? 0;
		usage.outputTokens += answer.usage?.output ?? 0;
		if (answer.stopReason === "error" || answer.stopReason === "aborted") return { ...usage, found: {}, failure: answer.errorMessage ?? answer.stopReason };
		if (answer.stopReason === "length") return { ...usage, found: {}, failure: CAP_FAILURE };
		const text = answer.content.flatMap((block) => (block.type === "text" ? [block.text] : [])).join("");
		const found = watcherFindings(text, watchers, turn);
		if (found) return { ...usage, found, failure: undefined };
		logBadReply(INVALID_JSON, text);
		messages.push(answer, { role: "user", content: JSON_AGAIN, timestamp: Date.now() });
	}
	return { ...usage, found: {}, failure: INVALID_JSON };
}

/** Appends one JSON line for a reply the watcher could not use to maintenance-watcher.log in the agent dir, with the raw reply capped. Never throws. */
function logBadReply(kind: string, raw: string) {
	try {
		fs.appendFileSync(path.join(getAgentDir(), "maintenance-watcher.log"), `${JSON.stringify({ time: new Date().toISOString(), kind, raw: raw.slice(0, 4000) })}\n`);
	} catch {
		// logging is best effort
	}
}

/** Asks the watcher model about one turn like askWatcher, returns a rejected call as a failure with no cost, and reports the call for each watcher. */
async function askAndReport(...args: Parameters<typeof askWatcher>) {
	const call = await askWatcher(...args).catch((error: unknown): WatcherCall => ({ cost: 0, inputTokens: 0, outputTokens: 0, found: {}, failure: String(error) }));
	for (const [index, { name, dry }] of args[3].entries()) reportCall(args[0], name, args[2], call, index, args[3].length, dry);
	return call;
}

/** Asks one call's watchers about a turn, each call with the Known work text built once for it, and each asked-again call only where its watchers still fit their budgets. */
async function askTurn(pi: ExtensionAPI, ctx: ExtensionContext, { affordable, running, refresh }: ReturnType<typeof watcherBudgets>, { model, watchers }: { model: Model; watchers: Watcher[] }, turn: string) {
	const first = await knownWork(watchers, turn), kept = affordable(model, watchers, turn, first);
	const send = async (group: Watcher[]) => { const known = group === kept ? first : await knownWork(group, turn); return group === kept || affordable(model, group, turn, known).length ? askAndReport(pi, ctx, model, group, turn, known) : undefined; };
	const names = kept.map(({ name }) => name);
	for (const name of names) running.add(name);
	refresh(ctx);
	try { return kept.length ? await askGrouped(send, kept) : []; } finally { for (const name of names) running.delete(name); refresh(ctx); }
}

/** Emits the `index`th watcher's share of a call (its model, outcome code, cost and counts split across the `count` watchers it served), never its turn or finding text. No call means the budget skipped it. */
function reportCall(pi: ExtensionAPI, watcher: string, model: { provider: string; id: string }, call?: WatcherCall, index = 0, count = 1, dry = false) {
	const { cost = 0, inputTokens = 0, outputTokens = 0, found = {}, failure = undefined } = call ?? {};
	const findings = found[watcher]?.length ?? 0;
	const outcome = !call ? "budget" : failure ? "failed" : findings ? (dry ? "would" : "findings") : "clean";
	const split = (value: number) => shareOf(value, index, count, Math.floor);
	pi.events.emit(WATCHER_EVENT, { watcher, model: `${model.provider}/${model.id}`, outcome, cost: shareOf(cost, index, count), inputTokens: split(inputTokens), outputTokens: split(outputTokens), findings });
}

/** Registers `/watcher`, which shows each watcher's state, spend, budget, call count and recent findings. */
function watcherCommand(pi: ExtensionAPI, { stateOf, watching }: ReturnType<typeof watcherBudgets>) {
	const summary = (ctx: ExtensionContext, watcher: Watcher) => {
		const { spent, calls, recent, exhausted } = stateOf(watcher.name);
		const problem = modelProblem(ctx, watcher);
		const state = watcherState(watcher, exhausted, watching(ctx, watcher), problem);
		const status = watcherStatus(state, problem);
		const cap = watcher.budget > 0 ? ` of $${watcher.budget.toFixed(2)}` : ", no cap,";
		const lines = [...(recent.length ? recent : ["- no findings"]), ...sourceNotes(watcher)];
		return [`${watcher.label}: ${status}, $${spent.toFixed(4)} spent${cap} over ${calls} call${calls === 1 ? "" : "s"}`, ...lines].join("\n");
	};
	pi.registerCommand("watcher", {
		description: "Show each watcher's spend and recent findings",
		handler: async (_args, ctx) => ctx.ui.notify(registry().map((watcher) => summary(ctx, watcher)).join("\n\n"), "info"),
	});
}

/** The watcher's configured model, undefined when it is unset or unknown. */
const resolveModel = (ctx: ExtensionContext, { model }: Watcher) => {
	const [provider, ...id] = model.split("/");
	return provider && id.length ? ctx.modelRegistry.find(provider, id.join("/")) : undefined;
};

/** Why the watcher has no model, naming its model setting, or undefined when it has one. */
const modelProblem = (ctx: ExtensionContext, watcher: Watcher) =>
	resolveModel(ctx, watcher) ? undefined : watcher.model ? `${watcher.settings.model} ${watcher.model} is not available` : `${watcher.settings.model} is not set`;

/** Each watcher's state by name, restored from the session at its start so a reload keeps it. */
function watcherStates(pi: ExtensionAPI) {
	const state = new Map<string, WatcherState>();
	pi.on("session_start", (_event, ctx) => {
		state.clear();
		for (const [name, saved] of Object.entries(savedStates(branchOf(ctx.sessionManager)))) state.set(name, saved);
	});
	const stateOf = (name: string) => {
		const each = state.get(name) ?? freshState();
		state.set(name, each);
		return each;
	};
	return { state, stateOf };
}

const WATCHERS_SHORTCUT = "ctrl+shift+e";

/** Sets the Watchers panel from `shown`, one summary line unless `expanded`, or clears it when nothing needs attention. */
function showWatchers(pi: ExtensionAPI, ctx: ExtensionContext, shown: { label: string; text: string }[] | undefined, expanded: boolean) {
	ctx.ui?.setWidget("watchers", shown ? panel((theme) => ({ title: "Watchers", meta: expanded ? String(shown.length) : `${shown.length}${DOT}${WATCHERS_SHORTCUT} expands`, rows: expanded ? shown.map((row) => ({ ...row, label: theme.fg("accent", row.label) })) : [] })) : undefined);
	pi.events.emit(PANEL_SET_EVENT, undefined);
}

/** Each watcher's spend and calls, pushing a one-time note to `notices` when its model is missing or its budget is spent. */
function watcherBudgets(pi: ExtensionAPI, notices: string[]) {
	const { state, stateOf } = watcherStates(pi);
	/** The watcher's configured model, or undefined with a one-time notice when it is unset or unknown. */
	const watcherModel = (ctx: ExtensionContext, watcher: Watcher) => {
		const model = resolveModel(ctx, watcher);
		const each = stateOf(watcher.name);
		if (!(model || each.missingNoted)) notices.push(watcher.model ? `${watcher.label}: ${watcher.model} is not available, so the watcher is off.` : missingModel(watcher));
		each.missingNoted ||= !model;
		return model;
	};

	const exhaust = (watcher: Watcher, skipped?: Model) => {
		if (skipped) reportCall(pi, watcher.name, skipped);
		if (!stateOf(watcher.name).exhausted) notices.push(budgetReached(watcher));
		stateOf(watcher.name).exhausted = true;
	};
	const watching = (ctx: ExtensionContext, watcher: Watcher) => watcher.on && (watcher.scope === "lead" || installedValue("maintenance") === true) && !stateOf(watcher.name).exhausted && !(watcher.afkQuiet && afkActive(getAgentDir(), ctx.sessionManager.getSessionId()));
	/** The watchers whose even share of the call's most cost, with `prompt` or their own system prompt plus `known`, fits their budget, stopping each other one. */
	const affordable = (model: Model, watchers: Watcher[], turn: string, known = "", prompt?: string): Watcher[] => {
		const most = maxCallCost(model.cost, [(prompt ?? watcherPrompt(watchers)) + known, watcherMessage(turn)]) / watchers.length;
		const over = watchers.filter((each) => each.budget > 0 && stateOf(each.name).spent + most > each.budget);
		for (const each of over) exhaust(each, model);
		const kept = watchers.filter((each) => !over.includes(each));
		return over.length && kept.length ? affordable(model, kept, turn, known, prompt) : kept;
	};

	/** The calls to make for one turn or user message, by `trigger`: one per group, each with the watchers on it that are on and `ready`. */
	const callsFor = (ctx: ExtensionContext, turn = "", trigger: Watcher["trigger"] = "turn", ready = (_watcher: Watcher) => true) => {
		const byModel = new Map<string, { model: Model; watchers: Watcher[] }>();
		for (const watcher of registry()) {
			const model = watcher.trigger === trigger && !watcher.after && !watcher.actions.length && !skipsTurn(watcher, turn) && ready(watcher) && watching(ctx, watcher) ? watcherModel(ctx, watcher) : undefined, key = groupKey(watcher);
			if (model) byModel.set(key, { model, watchers: [...(byModel.get(key)?.watchers ?? []), watcher] });
		}
		return [...byModel.values()];
	};

	/** Adds the `index`th of `count` shares of the call to the watcher's spend and calls, saves the state and any findings to the watcher's session entry, stops it at its budget, and returns its finding lines. */
	const charge = (watcher: Watcher, call: WatcherCall, index: number, count: number) => {
		const found = call.found[watcher.name] ?? [];
		const lines = found.map(findingLine(watcher));
		const each = stateOf(watcher.name);
		Object.assign(each, { spent: each.spent + shareOf(call.cost, index, count), calls: each.calls + 1, found: each.found + lines.length });
		each.recent = [...each.recent, ...lines].slice(-RECENT_FINDINGS);
		if (watcher.budget > 0 && each.spent >= watcher.budget) exhaust(watcher);
		pi.appendEntry(STATE_ENTRY, Object.fromEntries(state));
		if (watcher.sessionEntry && found.length && !watcher.dry) pi.appendEntry(watcher.sessionEntry, { findings: found });
		return lines;
	};
	const running = new Set<string>();
	let expanded = false; // collapsed by default
	/** Shows each watcher that is on, with its state, spend and findings, as a Watchers panel. */
	const refresh = (ctx: ExtensionContext) => {
		const rows = registry().map((watcher) => { const { spent, found, exhausted } = stateOf(watcher.name); return { name: watcher.name, state: watcherState(watcher, exhausted, watching(ctx, watcher), modelProblem(ctx, watcher)), running: running.has(watcher.name), spent, found }; });
		showWatchers(pi, ctx, watcherPanelRows(rows), expanded);
	};
	pi.registerShortcut(WATCHERS_SHORTCUT, { description: "Collapse or expand the watchers list", handler: (ctx) => { expanded = !expanded; refresh(ctx); } });
	for (const event of ["session_start", "turn_end", "model_select"] as const) pi.on(event as "turn_end", (_event, ctx) => refresh(ctx));
	return { stateOf, charge, callsFor, affordable, watching, watcherModel, running, refresh };
}

/** Passes each fork's settled turn that pi-context sends to `check`, with the session's context. */
function forkTurns(pi: ExtensionAPI, check: (ctx: ExtensionContext, fork: string, turn: string) => void) {
	let lastCtx: ExtensionContext | undefined;
	pi.on("session_start", (_event, ctx) => {
		lastCtx = ctx;
	});
	pi.events.on(FORK_TURN_EVENT, (data) => {
		const { fork, turn } = data as { fork: string; turn: string };
		if (lastCtx) check(lastCtx, fork, turn);
	});
}

/** The act line of each maintenance watcher kind that has one, keyed by the kind's label. */
function queueActs() {
	return Object.fromEntries(registry().flatMap((watcher) => watcher.scope === "maintenance" && watcher.act ? watcher.kinds.filter(([key]) => !watcher.actOn || watcher.actOn.includes(key)).map(([, label]) => [label, watcher.act as string]) : []));
}

/** Queues a maintenance watcher's findings for triage outside a maintaining session, returning whether it queued them. */
function queued(cwd: string, watcher: Watcher, found: string[]) {
	if (watcher.scope !== "maintenance" || maintenanceOn(cwd)) return false;
	queueFindings(getAgentDir(), cwd, found);
	return true;
}

/** Whether a watcher's finding lines call for its act line: any line, or one of an `actOn` kind. */
function acts(watcher: Watcher, lines: string[]) {
	const { actOn } = watcher;
	const labels = actOn && watcher.kinds.filter(([key]) => actOn.includes(key)).map(([, label]) => `- ${label}:`);
	return lines.some((line) => !labels || labels.some((label) => line.includes(label)));
}

/** A watcher's finding lines without the kinds only its follow-up watcher gets. */
function withoutFollowUpOnly(watcher: Watcher, found: string[]) {
	const hidden = (watcher.followUpOnly ?? []).map((kind) => `- ${watcher.kinds.find(([key]) => key === kind)?.[1] ?? kind}:`);
	return found.filter((line) => !hidden.some((prefix) => line.startsWith(prefix)));
}

/** Holds a finding about a queued user message until that message reaches the lead's context. `hold` returns the call to make once the finding is ready, `entered` is called with each message line that reaches the context. */
function messageGate(deliver: () => void) {
	const waiting = new Map<string, { asked: boolean; entered: boolean }>();
	return {
		hold(line: string) { const wait = { asked: false, entered: false }; waiting.set(line, wait); return () => { if (wait.entered) deliver(); else wait.asked = true; }; },
		entered(line: string) { const wait = waiting.get(line); if (!wait) return; waiting.delete(line); if (wait.asked) deliver(); else wait.entered = true; },
	};
}

/** Sends each lead user turn's delta in the background to each watcher that is on, one call per model, shows each call's findings in the UI, and sends them to the lead as a session message, waking an idle lead for a finding of a watcher that wakes. */
function watchTurns(pi: ExtensionAPI) {
	const delta: string[] = [];
	let [userSpoke, settledSpoke, inFlight, settled, wakes, held] = [false, false, false, 0, false, false];
	const [findings, notices]: string[][] = [[], []], budgets = watcherBudgets(pi, notices), turns = userTurns();
	const { callsFor } = budgets, charge = turns.counted(budgets.charge), followUp = toolFollowUp(pi, budgets, registry, reportCall, (call) => piChildRunner({ agentDir: getAgentDir(), extensions: [installedValue("watcherExtensions") ?? []].flat().map((each) => expandHome(String(each))) })(call), (raw) => logBadReply(INVALID_JSON, raw));
	watcherCommand(pi, budgets);

	pi.on("message_end", (event) => {
		const message = event.message as { role: string }, line = deltaLine(message);
		if (message.role === "user") userSpoke = true;
		if (line) delta.push(line);
		if (line) gate.entered(line);
	});
	/** Sends the findings and notices so far as one saved session message, which a reload keeps, starting a turn when a finding wakes the lead. */
	const takeContent = () => [watcherNote(findings.splice(0)), ...notices.splice(0)].filter(Boolean).join("\n");
	const gate = messageGate(() => deliver()), deliver = () => { const content = takeContent(); if (content) sendOrHold(pi, { customType: "failure-watch", content, display: false }, { deliverAs: "steer", triggerTurn: wakes }); wakes = false; };

	/** Keeps a watcher's finding lines, shows them in the UI and returns them. */
	const keep = (ctx: ExtensionContext, watcher: Watcher, found: string[], fork?: string) => {
		const lines = withoutFollowUpOnly(watcher, found).map((line) => (fork ? `fork ${fork}: ${line}` : line));
		if (watcher.dry || queued(ctx.cwd, watcher, withoutFollowUpOnly(watcher, found))) return lines;
		findings.push(...lines, ...(watcher.act && acts(watcher, lines) ? [watcher.act] : [])); wakes ||= watcher.wakes && lines.length > 0; held ||= watcher.name === "yappiness" && lines.length > 0;
		if (lines.length && ctx.hasUI) ctx.ui.notify([`${watcher.label} flagged:`, ...lines].join("\n"), "warning");
		return lines;
	};
	/** Charges a call to its watchers and keeps their findings, and a failure unless the call is asked again. A watcher with tool watchers after it has its findings held, then sent with what those find in the background, or alone if they find nothing. */
	const take = (ctx: ExtensionContext, group: Watcher[], call: WatcherCall, retried: boolean, turn: string, fork?: string) => {
		for (const [index, watcher] of group.entries()) {
			const lines = charge(watcher, call, index, group.length);
			if (!lines.length || watcher.dry || fork || !followUp.follows(ctx, watcher).length) keep(ctx, watcher, lines, fork); else detach(() => followUp(ctx, watcher, lines, turn, notices).then((ran) => { for (const each of [{ watcher, lines }, ...ran]) keep(ctx, each.watcher, each.lines); deliver(); }))();
		}
		if (call.failure && !retried) notices.push(`${group.map(({ label }) => label).join(" and ")} call failed: ${call.failure}`);
	};

	/** Asks each call's watchers about a turn or user message and keeps their findings. */
	const ask = (ctx: ExtensionContext, calls: ReturnType<typeof callsFor>, turn: string, fork?: string) => Promise.all(calls.map((call) => askTurn(pi, ctx, budgets, call, turn).then((results) => { for (const { watchers: group, call: result, retried } of results) take(ctx, group, result, retried, turn, fork); budgets.refresh(ctx); })));
	/** Sends the delta up to the last settle when a user message came before it and no call is running, then checks again once the calls end. */
	const check = (ctx: ExtensionContext, block = false): Promise<void> | void => {
		if (inFlight) return;
		const [turn, spoke] = [delta.splice(0, settled).join("\n"), settledSpoke]; [settled, settledSpoke] = [0, false];
		const calls = spoke ? callsFor(ctx, turn, "turn", turns.spoke(registry())) : [];
		if (!calls.length) return block ? undefined : deliver();
		let done: Promise<unknown> | undefined; inFlight = true;
		detach(() => (done = ask(ctx, calls, turn).then(() => { inFlight = false; if (!block) deliver(); check(ctx, block); })))();
		return block ? done?.then(() => undefined, () => undefined) : undefined;
	};

	/** Asks the user-message watchers about each user message in the background as it arrives, one message at a time so each call sees the budget the last one spent, so their findings steer the same run. */
	let asking: Promise<unknown> = Promise.resolve(), queue = (run: () => Promise<unknown> | undefined) => { const next = asking.then(run); asking = next.catch(() => undefined); detach(() => next)(); }; forkTurns(pi, (ctx, fork, turn) => queue(() => { const calls = callsFor(ctx, turn, "turn", (watcher) => FORK_WATCHERS.has(watcher.name)); return calls.length ? ask(ctx, calls, turn, fork).then(deliver) : undefined; }));
	pi.on("input", (event, ctx) => { const message = event.source === "extension" ? "" : deltaLine({ role: "user", content: event.text }); if (!message) return; queue(() => { const calls = callsFor(ctx, message, "user_message"); if (!calls.length) return undefined; const asked = ctx.isIdle?.() ? undefined : gate.hold(message); return ask(ctx, calls, message).then(() => asked?.()); }); });
	pi.on("agent_before_settle", async (event, ctx) => {
		[settled, settledSpoke, userSpoke] = [delta.length, settledSpoke || userSpoke, false]; const block = installedValue("yappinessWatcherBlock") === true; await check(ctx, block); const hold = block && held; held = false; if (block && !hold) deliver(); const content = hold ? takeContent() : "";
		if (content) { wakes = false; return { entries: [...event.entries, { type: "custom_message" as const, customType: "failure-watch", content, display: false }], continue: true }; }
	});

	/** Waits for the user-message watchers, then returns the findings so they ride on the turn's first request as a saved message, which an idle lead has not sent yet. */
	return async () => { await asking; const content = takeContent(); wakes = false; return content; };
}

/** Registers `maintenance_queue` for a maintaining session, hidden elsewhere, and returns the note telling a maintaining session of findings queued since its last note. */
function maintenanceQueue(pi: ExtensionAPI) {
	let noted = 0;
	pi.on("session_start", (_event, ctx) => {
		if (!maintenanceOn(ctx.cwd)) pi.setActiveTools(pi.getActiveTools().filter((name) => name !== "maintenance_queue"));
	});
	pi.registerTool({
		name: "maintenance_queue",
		label: "Maintenance queue",
		description: "List the open maintenance findings other sessions queued, grouped by kind, or resolve them by id once filed or dismissed.",
		promptSnippet: "List or resolve queued maintenance findings",
		parameters: QUEUE_PARAMETERS,
		async execute(_toolCallId, params) {
			const text = params.action === "resolve" ? `Resolved ${resolveQueued(getAgentDir(), params.ids ?? [])} findings.` : queueListing(queuedFindings(getAgentDir()), queueActs());
			return { content: [{ type: "text", text }], details: {} };
		},
	});
	return (ctx: ExtensionContext) => {
		if (!maintenanceOn(ctx.cwd)) return undefined;
		const count = queuedFindings(getAgentDir()).length, grew = count > noted;
		noted = count;
		return grew ? `Maintenance queue: ${count} open maintenance findings from other sessions. List them with the maintenance_queue tool, file an issue for each real problem, and resolve each one you file or dismiss.` : undefined;
	};
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_CONTEXT_CHILD) return;
	const failures = failureWatch();
	watchRetrospective(pi);
	const attach = watchTurns(pi);
	pi.on("session_shutdown", toolWatcherKill);

	pi.on("tool_result", (event, ctx) => {
		if (!maintenanceOn(ctx.cwd)) return;
		const { toolName, isError, details } = event;
		failures.result({ toolName, input: event.input as Record<string, unknown> | undefined, isError, text: textOf(event.content as Block[]), details, prefix: pi.getSettings().shellCommandPrefix ?? "" });
	});

	const queueNote = maintenanceQueue(pi);
	pi.on("before_agent_start", async (_event, ctx) => {
		const note = [failures.note(), queueNote(ctx), await attach()].filter(Boolean).join("\n");
		return note ? { message: { customType: "failure-watch", content: note, display: false } } : undefined;
	});
}
