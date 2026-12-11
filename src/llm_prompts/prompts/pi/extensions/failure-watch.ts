// In maintenance mode, flags each failed tool call of the lead (a bash call by the command that set its exit code, skipping a trailing grep, pgrep, diff or test that found nothing, and a guard or hook refusal) and tells it to start an investigation fork for each new class of failure and track it to a fix.
// A failure whose identical call (same tool and input, or for a codemode script its failed nested call) later succeeds is dropped, as a one-off fault such as an MCP timeout or a confirm-then-retry guard.
// A failure no later call of its turn acted on (a successful retry of the same command or target path, a memory write, or an owning call) is marked so, with a MUST to act on it, and stays in each note until then.
// An owning call (a fork, fork_resume or fork_steer, or a `work` add, link or start) also marks each class its input names covered, so later failures of it need no action.
// Also reminds the lead to run the retrospective skill only at a task end or a compaction, once `cline-hook retro-count --get` reads 5 or more: on the `work done` result, and once at the settle after a compaction unless it reads the installed skill or a user message loads it with `/skill:retrospective`, or a bash call runs `cline-hook retro-count --reset`, first.
// Runs the watchers of the registry in core/watcher/: the built-in maintenance watcher (maintenance mode only), frustration watcher and memory watcher (any lead session), the built-in distill watcher, and each custom one from `[[watchers]]` in config.toml. A tool watcher (one with tools and an after watcher) runs as a `pi -p` child with only its MCP tools on each turn its after watcher flagged, and that watcher's findings are held and sent with its findings, or alone when it finds nothing. Sends the delta of each lead user turn to each watcher's cheap model in the background at its settle, one call per model (or per watcher with `isolate`) with its cost split evenly between the watchers it serves, adding the text of each context source a watcher names, and asking an unparsable shared reply again for each watcher alone, shows each watcher's findings over the confidence threshold as a UI notice when they arrive, and sends them at once as a saved session message, which wakes an idle lead for a maintenance finding and waits for the next turn for a memory candidate. It never uses the main model. Keeps each watcher's spend, calls and recent findings in a `watcher-state` session entry, so a reload keeps them. Emits each watcher's share of each call (watcher, model, outcome code, cost, token counts and findings count) on the `maintenance-watcher:call` event, for session-telemetry, and records each call's usage with `pi.appendUsage` for the footer and session totals.
// Commands: /watcher (each watcher's state, spend and recent findings)
// Config: maintenance and maintenanceDir in pi-context/forks.json (see pi-context/installed.ts)
// Config: maintenanceWatcher, watcherModel (<provider>/<id>) and watcherBudgetUsd (0: no cap), frustrationWatcher, frustrationWatcherModel and frustrationWatcherBudgetUsd, and memoryWatcher, memoryWatcherModel and memoryWatcherBudgetUsd, memoryDistill and memoryDistillBudgetUsd, workWatcher, workWatcherModel, workWatcherBudgetUsd and workWatcherDryRun (default true), agreeabilityWatcher, agreeabilityWatcherModel and agreeabilityWatcherBudgetUsd, watcherExtensions (extension paths a tool watcher's child loads), and watchers (each custom watcher's name, label, flags, scope, enabled, model, budgetUsd, context, isolate, dryRun, tools, after, task and before), in pi-context/forks.json
// Config: settings.json shellCommandPrefix (with pipefail, a trailing grep or test that found nothing still counts)
// Env: PI_CONTEXT_CHILD (set in a delegate, which is not watched), PI_WATCHER_PI (the command a tool watcher's child runs in place of pi, for tests)
import { createHash } from "node:crypto";
import path from "node:path";
import { type ExtensionAPI, type ExtensionContext, getAgentDir } from "@earendil-works/pi-coding-agent";
import { detach } from "./core/detached.js";
import { toolFollowUp } from "./core/watch/tool-watcher.js";
import { textOf } from "./core/value/index.js";
import { INVALID_JSON, MAX_OUTPUT_TOKENS, RECENT_FINDINGS, STATE_ENTRY, WATCHER_EVENT, type Finding, type Watcher, type WatcherState, askGrouped, budgetReached, freshState, groupKey, knownWork, skipsTurn, watcherStatus, sourceNotes, savedStates, deltaLine, findingLine, maxCallCost, missingModel, shareOf, watcherNote, watcherFindings, userTurns, watcherPrompt, watcherRegistry } from "./core/watcher/index.js";
import { afkActive } from "./pi-context/afk-state.ts";
import { branchOf } from "./pi-context/branch.ts";
import { installedValue, maintenanceOn } from "./pi-context/installed.ts";
import { expandHome } from "./pi-context/roles.ts";
import "./core/watcher-sources/index.js";
const CLASS_CHARS = 120;
const VARIABLE_PART = /"[^"]*"|'[^']*'|`[^`]*`|\b(?:tier|tool|name) [^\s:]+|\d+/g;
const GUARD_REFUSAL = /\b(?:again|force: true)\b[^\n]*\banyway\b|\bMUST\b[^\n]*\bbefore running\b/;
const NO_MATCH_LAST_STAGE = /(?:^|\|)\s*(?:(?:grep|egrep|fgrep|rg|pgrep|diff|cmp|test|\[)\s|git(?:\s+(?:-C\s+\S+|-P|--no-pager))*\s+(?:grep\s|diff\s[^|]*(?:--quiet|--exit-code)(?:\s|$)|merge-base\s+--is-ancestor\s|rev-parse\s+--verify\s|cat-file\s+-e\s|ls-files\s+--error-unmatch\s))[^|]*$/;
const QUOTED_OR_REDIRECT = /"(?:[^"\\]|\\.)*"|'[^']*'|\d*[<>]&\d+|\d*>&?-/g;
const FORK_TOOLS = new Set(["fork", "fork_resume", "fork_steer"]);
const MEMORY_WRITE = /mcp__memory__(?:add_observations|create_entities|edit_observation|vote)/;
const OWNING_WORK_ACTIONS = new Set(["add", "link", "start"]);
/** Matches the session count at which cline-hooks reminds of a retrospective. */
const RETROSPECTIVE_SESSIONS = 5;
const RETROSPECTIVE_DUE = "Maintenance mode: retrospective due: you MUST run the retrospective skill.";

type Block = { type: string; text?: string };

const EXIT_LINE = /^Command exited with code (\d+)[ \t]*$/gm;
const lastExit = (text: string) => [...text.matchAll(EXIT_LINE)].at(-1);
const exitCode = (text: string) => lastExit(text)?.[1];
/** The output up to its last exit line, so a note appended after it is ignored. */
const untilExit = (text: string) => {
	const exit = lastExit(text);
	return exit ? text.slice(0, exit.index + exit[0].length) : text;
};

/** The command with quoted text and fd redirections masked, so their `;`, `&` or `|` do not split it. */
const masked = (command: string) => command.trim().replace(QUOTED_OR_REDIRECT, "_");

/** The masked command without a leading `cd <dir> &&`, whose failure prints an error and so still counts. */
const afterCd = (command: string) => masked(command).replace(/^cd\s+\S+\s*&&\s*/, "");

/** The command that set the exit status, and its exit code. That is the last `;` or newline part's last pipe stage, past a closing `done` or `fi` and an opening `do` or `then`. Where the part chains with `&&` or `||` or runs under pipefail, any command of it could have failed, so it names the part's first one. */
const bashTool = (command: string, prefix = "") => {
	const part = (afterCd(command).split(/;|\n/).map((each) => each.trim().replace(/^(?:do|then|else)\s+/, "")).filter((each) => !/^(?:done|fi|esac|\})$/.test(each)).at(-1) ?? "").trim();
	return `bash[${(/&&|\|\|/.test(part) || /pipefail/.test(`${command} ${prefix}`) ? part : (part.split("|").at(-1) ?? "").trim()).split(/[\s;&|]/)[0]}]`;
};
const bashClass = (command: string, text: string, prefix = "") => `${bashTool(command, prefix)} exit ${exitCode(text) ?? "?"}`;

const FIRST_STAGE = /\s*(?:\||&&|;).*$/s;

/** A short hash of the tool and its exact input, which a retry repeats to show a failure was a one-off. */
const exactCall = (toolName: string, input: Record<string, unknown> | undefined) =>
	createHash("sha256").update(`${toolName} ${JSON.stringify(input ?? {})}`).digest("hex").slice(0, 12);

type NestedCall = { name: string; args: string; status: string };

/** The exact-call hashes of a codemode script's nested calls with this status. */
const nestedCalls = (details: unknown, status: string) =>
	((details as { calls?: NestedCall[] } | undefined)?.calls ?? []).filter((each) => each.status === status).map((each) => exactCall(each.name, { args: each.args }));

/** The call a successful retry must repeat: a bash call's first stage after any `cd <dir> &&`, else the tool and its target path. */
const callOf = (toolName: string, input: Record<string, unknown> | undefined) =>
	toolName === "bash"
		? afterCd(String(input?.command ?? "")).replace(FIRST_STAGE, "")
		: `${toolName} ${input?.path ?? input?.file_path ?? ""}`;

/** Whether a successful call is a fork or a work add, link or start. */
const owns = (toolName: string, input: Record<string, unknown> | undefined) =>
	FORK_TOOLS.has(toolName) || (toolName === "work" && OWNING_WORK_ACTIONS.has(String(input?.action)));

/**
 * A single pipeline, after any leading `cd <dir> &&`, whose last stage is grep, rg, pgrep, diff, cmp, test, `[` or a git query (grep, diff --quiet, merge-base --is-ancestor, rev-parse --verify), that exits 1 and prints at most a count or `(no output)`, found nothing, which is an answer, not a fault.
 * A guard or hook refusal that asks to repeat the call anyway or to read a skill part first is a prompt, not a fault. A command list could mean an earlier failure, so it still counts, unless the last `;` or newline part is itself such a pipeline, or the list joins with `&&` and printed a count, which shows its last stage ran.
 * A `;` or newline list exits with its last part, so earlier output does not count when that part is such a pipeline.
 * `||`, pipefail (in the command or the shell prefix) or other output still count.
 * shortcut: escaped `|` or spaces and quoted command names are not parsed, so such a call may count or be skipped wrongly. Parse the command with a shell lexer if that shows up.
 */
const isNoMatch = (command: string, text: string, prefix: string) => {
	if (GUARD_REFUSAL.test(text)) return true;
	const exitOnly = /^\s*(?:(?:\d+|\(no output\))\s*)?Command exited with code 1\s*$/.test(untilExit(text));
	const parts = afterCd(command).split(/;|\n/);
	if (!exitOnly && !(parts.length > 1 && /Command exited with code 1\s*$/.test(untilExit(text)))) return false;
	const last = afterCd(parts.at(-1) ?? "");
	const bad = !exitOnly || !/^\s*\d/.test(text) ? /\|\||&|pipefail/ : /\|\||(?<!&)&(?!&)|pipefail/;
	return !bad.test(`${last} ${/pipefail/.test(`${command} ${prefix}`) ? "pipefail" : ""}`) && NO_MATCH_LAST_STAGE.test(exitOnly ? (afterCd(command).split(/&&|;|\n/).at(-1) ?? "") : last);
};

/** The tool and its error line (a codemode script's `Script error:` line, else the first line past its header) with quoted names, a name after `tier`, `tool` or `name`, and numbers cut out, so one fault gives one class. */
export function failureClass(toolName: string, content: Block[]): string {
	return `${toolName}: ${failureLine(content).replace(VARIABLE_PART, (part) => (/^[a-z]+ /.test(part) ? `${part.split(" ")[0]} _` : "_")).slice(0, CLASS_CHARS)}`;
}

const texts = (value: unknown): string[] => (typeof value === "string" ? [value] : value && typeof value === "object" ? Object.values(value).flatMap(texts) : []);

/** The raw error line, as the note shows it. */
function failureLine(content: Block[]): string {
	const text = textOf(content);
	const line =
		/^Script error:\s*(.+)$/m.exec(text)?.[1] ??
		/^Script failed:\s*(.+)$/m.exec(text)?.[1] ??
		text.split("\n").find((each) => each.trim() && !/^(Script (failed|error|completed)|Wall time|Output:)/.test(each.trim())) ??
		text.split("\n")[0] ??
		"";
	return line.trim();
}

type Entry = { failure: string; shown: string; count: number; isNew: boolean; open: boolean; covered: boolean };

const noteText = (entries: Entry[]) =>
	[
		"Maintenance mode: failed tool calls since the last turn:",
		...entries.map(({ shown, count, isNew, open, covered }) => `- ${isNew ? "NEW " : ""}${shown} (x${count})${open ? ", not acted on" : covered ? ", covered" : ""}`),
		...(entries.some(({ isNew }) => isNew)
			? [
					"MUST start an investigation fork for each NEW class, `work add` it, and track it to a fix. Do not only record it. Where a fork or ask already owns the class, `fork_steer` that fork or `work link` that ask instead, which marks the class covered.",
				]
			: []),
		...(entries.some(({ open }) => open)
			? ["MUST act on each failure marked not acted on in your next call: fix its cause and record the mistake and fix in memory, or hand it to a fork or work ask."]
			: []),
	].join("\n");

/** The session count since the last retrospective, from `cline-hook retro-count --get`, or Infinity when it cannot be read. */
async function sessionsSinceRetrospective(pi: ExtensionAPI): Promise<number> {
	try {
		const result = await pi.exec("cline-hook", ["retro-count", "--get"]);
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
		if (event.toolName === "bash" && /\bcline-hook retro-count --reset\b/.test(String(input?.command ?? ""))) retrospectiveDue = false;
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

/** Asks the watcher model about one turn for these watchers, records the call's usage for the session totals, and returns the call's cost, token counts, each watcher's findings, and any failure. */
async function askWatcher(pi: ExtensionAPI, ctx: ExtensionContext, model: Model, watchers: Watcher[], turn: string, known: string): Promise<WatcherCall> {
	const answer = await ctx.modelRegistry
		.streamSimple(model, { systemPrompt: watcherPrompt(watchers) + known, messages: [{ role: "user", content: turn, timestamp: Date.now() }] }, { maxTokens: MAX_OUTPUT_TOKENS, cacheRetention: "none" })
		.result();
	if (answer.usage) pi.appendUsage({ kind: "watcher", provider: model.provider, model: model.id, usage: answer.usage, note: watchers.map(({ name }) => name).join(", ") });
	const usage = { cost: answer.usage?.cost?.total ?? 0, inputTokens: answer.usage?.input ?? 0, outputTokens: answer.usage?.output ?? 0 };
	if (answer.stopReason === "error" || answer.stopReason === "aborted") return { ...usage, found: {}, failure: answer.errorMessage ?? answer.stopReason };
	const text = answer.content.flatMap((block) => (block.type === "text" ? [block.text] : [])).join("");
	const found = watcherFindings(text, watchers);
	return { ...usage, found: found ?? {}, failure: found ? undefined : INVALID_JSON };
}

/** Asks the watcher model about one turn like askWatcher, returns a rejected call as a failure with no cost, and reports the call for each watcher. */
async function askAndReport(...args: Parameters<typeof askWatcher>) {
	const call = await askWatcher(...args).catch((error: unknown): WatcherCall => ({ cost: 0, inputTokens: 0, outputTokens: 0, found: {}, failure: String(error) }));
	for (const [index, { name, dry }] of args[3].entries()) reportCall(args[0], name, args[2], call, index, args[3].length, dry);
	return call;
}

/** Asks one call's watchers about a turn, each call with the Known work text built once for it, and each asked-again call only where its watchers still fit their budgets. */
async function askTurn(pi: ExtensionAPI, ctx: ExtensionContext, { affordable }: ReturnType<typeof watcherBudgets>, { model, watchers }: { model: Model; watchers: Watcher[] }, turn: string) {
	const first = await knownWork(watchers, turn), kept = affordable(model, watchers, turn, first);
	const send = async (group: Watcher[]) => { const known = group === kept ? first : await knownWork(group, turn); return group === kept || affordable(model, group, turn, known).length ? askAndReport(pi, ctx, model, group, turn, known) : undefined; };
	return kept.length ? askGrouped(send, kept) : [];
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
		const status = watcherStatus(watcher, exhausted, watching(ctx, watcher), problem);
		const cap = watcher.budget > 0 ? ` of $${watcher.budget.toFixed(2)}` : ", no cap,";
		const lines = [...(recent.length ? recent : ["- no findings"]), ...sourceNotes(watcher)];
		return [`${watcher.label}: ${status}${watcher.dry && status === "on" ? " (dry run)" : ""}, $${spent.toFixed(4)} spent${cap} over ${calls} call${calls === 1 ? "" : "s"}`, ...lines].join("\n");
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
	const watching = (ctx: ExtensionContext, watcher: Watcher) => watcher.on && (watcher.scope === "lead" || maintenanceOn(ctx.cwd)) && !stateOf(watcher.name).exhausted && !(watcher.afkQuiet && afkActive(getAgentDir(), ctx.sessionManager.getSessionId()));
	/** The watchers whose even share of the call's most cost, with `prompt` or their own system prompt plus `known`, fits their budget, stopping each other one. */
	const affordable = (model: Model, watchers: Watcher[], turn: string, known = "", prompt?: string): Watcher[] => {
		const most = maxCallCost(model.cost, [(prompt ?? watcherPrompt(watchers)) + known, turn]) / watchers.length;
		const over = watchers.filter((each) => each.budget > 0 && stateOf(each.name).spent + most > each.budget);
		for (const each of over) exhaust(each, model);
		const kept = watchers.filter((each) => !over.includes(each));
		return over.length && kept.length ? affordable(model, kept, turn, known, prompt) : kept;
	};

	/** The calls to make for one turn: one per group, each with the watchers on it that are on and `ready`. */
	const callsFor = (ctx: ExtensionContext, turn = "", ready = (_watcher: Watcher) => true) => {
		const byModel = new Map<string, { model: Model; watchers: Watcher[] }>();
		for (const watcher of registry()) {
			const model = !watcher.after && !watcher.actions.length && !skipsTurn(watcher, turn) && ready(watcher) && watching(ctx, watcher) ? watcherModel(ctx, watcher) : undefined, key = groupKey(watcher);
			if (model) byModel.set(key, { model, watchers: [...(byModel.get(key)?.watchers ?? []), watcher] });
		}
		return [...byModel.values()];
	};

	/** Adds the `index`th of `count` shares of the call to the watcher's spend and calls, saves the state and any findings to the watcher's session entry, stops it at its budget, and returns its finding lines. */
	const charge = (watcher: Watcher, call: WatcherCall, index: number, count: number) => {
		const found = call.found[watcher.name] ?? [];
		const lines = found.map(findingLine(watcher));
		const each = stateOf(watcher.name);
		each.spent += shareOf(call.cost, index, count);
		each.calls++;
		each.recent = [...each.recent, ...lines].slice(-RECENT_FINDINGS);
		if (watcher.budget > 0 && each.spent >= watcher.budget) exhaust(watcher);
		pi.appendEntry(STATE_ENTRY, Object.fromEntries(state));
		if (watcher.sessionEntry && found.length && !watcher.dry) pi.appendEntry(watcher.sessionEntry, { findings: found });
		return lines;
	};

	return { stateOf, charge, callsFor, affordable, watching, watcherModel };
}

/** Sends each lead user turn's delta in the background to each watcher that is on, one call per model, shows each call's findings in the UI, and sends them to the lead as a session message, waking an idle lead for a finding of a watcher that wakes. */
function watchTurns(pi: ExtensionAPI) {
	const delta: string[] = [];
	let [userSpoke, settledSpoke, inFlight, settled, wakes] = [false, false, false, 0, false];
	const [findings, notices]: string[][] = [[], []];
	const budgets = watcherBudgets(pi, notices), turns = userTurns();
	const { callsFor } = budgets, charge = turns.counted(budgets.charge), followUp = toolFollowUp(pi, budgets, registry, reportCall, () => ({ agentDir: getAgentDir(), extensions: [installedValue("watcherExtensions") ?? []].flat().map((each) => expandHome(String(each))) }));
	watcherCommand(pi, budgets);

	pi.on("message_end", (event) => {
		const message = event.message as { role: string }, line = deltaLine(message);
		if (message.role === "user") userSpoke = true;
		if (line) delta.push(line);
	});

	/** Sends the findings and notices so far as one saved session message, which a reload keeps, starting a turn when a finding wakes the lead. */
	const deliver = () => {
		const content = [watcherNote(findings.splice(0)), ...notices.splice(0)].filter(Boolean).join("\n");
		if (content) pi.sendMessage({ customType: "failure-watch", content, display: false }, { deliverAs: "steer", triggerTurn: wakes });
		wakes = false;
	};

	/** Keeps a watcher's finding lines, shows them in the UI and returns them. */
	const keep = (ctx: ExtensionContext, watcher: Watcher, lines: string[]) => {
		if (watcher.dry) return lines;
		findings.push(...lines, ...(lines.length && watcher.act ? [watcher.act] : [])); wakes ||= watcher.wakes && lines.length > 0;
		if (lines.length && ctx.hasUI) ctx.ui.notify([`${watcher.label} flagged:`, ...lines].join("\n"), "warning");
		return lines;
	};
	/** Charges a call to its watchers and keeps their findings, and a failure unless the call is asked again. A watcher with tool watchers after it has its findings held, then sent with what those find in the background, or alone if they find nothing. */
	const take = (ctx: ExtensionContext, group: Watcher[], call: WatcherCall, retried: boolean, turn: string) => {
		for (const [index, watcher] of group.entries()) {
			const lines = charge(watcher, call, index, group.length);
			if (!lines.length || watcher.dry || !followUp.follows(ctx, watcher).length) keep(ctx, watcher, lines); else detach(() => followUp(ctx, watcher, lines, turn, notices).then((ran) => { for (const each of [{ watcher, lines }, ...ran]) keep(ctx, each.watcher, each.lines); deliver(); }))();
		}
		if (call.failure && !retried) notices.push(`${group.map(({ label }) => label).join(" and ")} call failed: ${call.failure}`);
	};

	/** Sends the delta up to the last settle when a user message came before it and no call is running, then checks again once the calls end. */
	const check = (ctx: ExtensionContext) => {
		if (inFlight) return;
		const [turn, spoke] = [delta.splice(0, settled).join("\n"), settledSpoke];
		[settled, settledSpoke] = [0, false];
		const calls = spoke ? callsFor(ctx, turn, turns.spoke(registry())) : [];
		if (!calls.length) return deliver();
		inFlight = true;
		detach(() =>
			Promise.all(calls.map((call) => askTurn(pi, ctx, budgets, call, turn).then((results) => { for (const { watchers: group, call: result, retried } of results) take(ctx, group, result, retried, turn); }))).then(() => {
				inFlight = false;
				deliver();
				check(ctx);
			}),
		)();
	};

	pi.on("agent_before_settle", (_event, ctx) => {
		[settled, settledSpoke, userSpoke] = [delta.length, settledSpoke || userSpoke, false];
		check(ctx);
	});
}

/** Failures by class, with how often each exact call, by hash, failed. */
type Pending = Map<string, { shown: string; count: number; isNew: boolean; call: string; exact: Map<string, number>; open: boolean; noted: boolean }>;

/** Drops each unnoted failure of these exact calls, and a class left with none, as the calls now work. */
function dropRetried(pending: Pending, known: Set<string>, exacts: string[]) {
	for (const [exact, [failure, each]] of exacts.flatMap((exact) => [...pending].map((entry) => [exact, entry] as const))) {
		const repeats = each.exact.get(exact);
		if (each.noted || !repeats) continue;
		each.exact.delete(exact);
		each.count -= repeats;
		if (each.exact.size) continue;
		pending.delete(failure);
		if (each.isNew) known.delete(failure);
	}
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_CONTEXT_CHILD) return;
	const known = new Set<string>();
	const covered = new Set<string>();
	watchRetrospective(pi);
	watchTurns(pi);
	let pending: Pending = new Map();

	const actOn = (toolName: string, input: Record<string, unknown> | undefined, details: unknown) => {
		dropRetried(pending, known, [exactCall(toolName, input), ...nestedCalls(details, "ok")]);
		const owned = owns(toolName, input) ? texts(input).join("\n") : "";
		const wrote = MEMORY_WRITE.test(toolName);
		const call = callOf(toolName, input);
		for (const [failure, each] of pending) {
			const covers = [failure, each.shown].some((text) => owned.includes(text));
			if (covers) covered.add(failure);
			if (!(covers || wrote || each.call === call)) continue;
			each.open = false;
			if (each.noted && !covers) pending.delete(failure);
		}
	};

	/** Adds a failure to its class, counting a class an earlier note showed afresh. */
	const record = (failure: string, shown: string, call: string, exact: string) => {
		const seen = pending.get(failure);
		const fresh = seen?.noted ? undefined : seen;
		const repeats = new Map(fresh?.exact);
		repeats.set(exact, (repeats.get(exact) ?? 0) + 1);
		pending.set(failure, { shown, count: (fresh?.count ?? 0) + 1, isNew: seen?.isNew ?? !known.has(failure), call, exact: repeats, open: !covered.has(failure), noted: false });
		known.add(failure);
	};

	const shellPrefix = () => pi.getSettings().shellCommandPrefix ?? "";
	pi.on("tool_result", (event, ctx) => {
		if (!maintenanceOn(ctx.cwd)) return;
		const input = event.input as Record<string, unknown> | undefined;
		if (!event.isError) return actOn(event.toolName, input, event.details);
		const call = callOf(event.toolName, input);
		const command = event.toolName === "bash" ? String(input?.command ?? "") : "";
		const text = textOf(event.content as Block[]);
		if (isNoMatch(command, text, shellPrefix())) return;
		const failure = command ? bashClass(command, text, shellPrefix()) : failureClass(event.toolName, event.content as Block[]);
		const shown = command ? failure : `${event.toolName}: ${failureLine(event.content as Block[]).slice(0, CLASS_CHARS)}`;
		record(failure, shown, call, nestedCalls(event.details, "error")[0] ?? exactCall(event.toolName, input));
	});

	pi.on("before_agent_start", () => {
		if (!pending.size) return undefined;
		const entries = [...pending].map(([failure, each]) => ({ failure, ...each, isNew: each.isNew && !covered.has(failure) }));
		pending = new Map(entries.filter(({ open }) => open).map(({ failure, ...each }) => [failure, { ...each, isNew: false, noted: true }]));
		return { message: { customType: "failure-watch", content: noteText(entries.map((each) => ({ ...each, covered: covered.has(each.failure) }))), display: false } };
	});
}
