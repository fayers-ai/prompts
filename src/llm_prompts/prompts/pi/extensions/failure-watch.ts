// In maintenance mode, flags each failed tool call of the lead (a bash call by its command and exit code, skipping a trailing grep or test that found nothing) and tells it to start an investigation fork for each new class of failure and track it to a fix.
// A failure whose identical call (same tool and input, or for a codemode script its failed nested call) later succeeds is dropped, as a one-off fault such as an MCP timeout or a confirm-then-retry guard.
// A failure no later call of its turn acted on (a successful retry of the same command or target path, a memory write, or an owning call) is marked so, with a MUST to act on it, and stays in each note until then.
// An owning call (a fork, fork_resume or fork_steer, or a `work` add, link or start) also marks each class its input names covered, so later failures of it need no action.
// Also reminds the lead to run the retrospective skill only at a task end or a compaction, once `cline-hook retro-count --get` reads 5 or more: on the `work done` result, and once at the settle after a compaction unless it reads the installed skill or a user message loads it with `/skill:retrospective`, or a bash call runs `cline-hook retro-count --reset`, first.
// With the maintenance watcher (maintenance mode only) or the memory watcher (any lead session) on, sends the delta of each lead user turn to a cheap model in the background at its settle, one call per model with its cost split evenly between the watchers it serves, and adds the findings over the confidence threshold to the next note. It never uses the main model. Emits each watcher's share of each call (watcher, model, outcome code, cost, token counts and findings count) on the `maintenance-watcher:call` event, for session-telemetry, and records each call's usage with `pi.appendUsage` for the footer and session totals.
// Commands: /watcher (each watcher's state, spend and recent findings)
// Config: maintenance and maintenanceDir in pi-context/forks.json (see pi-context/installed.ts)
// Config: maintenanceWatcher, watcherModel (<provider>/<id>) and watcherBudgetUsd (0: no cap), and memoryWatcher, memoryWatcherModel and memoryWatcherBudgetUsd, in pi-context/forks.json
// Config: settings.json shellCommandPrefix (with pipefail, a trailing grep or test that found nothing still counts)
// Env: PI_CONTEXT_CHILD (set in a delegate, which is not watched)
import { createHash } from "node:crypto";
import path from "node:path";
import { type ExtensionAPI, type ExtensionContext, getAgentDir } from "@earendil-works/pi-coding-agent";
import { detach } from "./core/detached.js";
import { MAX_OUTPUT_TOKENS, WATCHER_EVENT, WATCHERS, type WatcherName, budgetReached, deltaLine, findingLines, maxCallCost, missingModel, watcherNote, watcherPrompt } from "./core/watcher.js";
import { installedValue, maintenanceOn } from "./pi-context/installed.ts";
import { expandHome } from "./pi-context/roles.ts";

const CLASS_CHARS = 120;
const VARIABLE_PART = /"[^"]*"|'[^']*'|`[^`]*`|\b(?:tier|tool|name) [^\s:]+|\d+/g;

const NO_MATCH_LAST_STAGE = /(?:^|\|)\s*(?:grep|rg|test|\[|git(?:\s+-C\s+\S+)?\s+grep)\s[^|]*$/;
const QUOTED_OR_REDIRECT = /"(?:[^"\\]|\\.)*"|'[^']*'|\d*[<>]&\d+|\d*>&?-/g;
const FORK_TOOLS = new Set(["fork", "fork_resume", "fork_steer"]);
const MEMORY_WRITE = /mcp__memory__(?:add_observations|create_entities|edit_observation|vote)/;
const OWNING_WORK_ACTIONS = new Set(["add", "link", "start"]);
/** Matches the session count at which cline-hooks reminds of a retrospective. */
const RETROSPECTIVE_SESSIONS = 5;
const RETROSPECTIVE_DUE = "Maintenance mode: retrospective due: you MUST run the retrospective skill.";

type Block = { type: string; text?: string };

const textOf = (content: Block[]) => content.flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");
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

/** The command's first word after any leading `cd <dir> &&`, and its exit code. */
const bashTool = (command: string) => `bash[${afterCd(command).split(/[\s;&|]/)[0]}]`;
const bashClass = (command: string, text: string) => `${bashTool(command)} exit ${exitCode(text) ?? "?"}`;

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
 * A single pipeline, after any leading `cd <dir> &&`, whose last stage is grep, rg, git grep, test or `[`, that exits 1 and prints at most a count or `(no output)`, found nothing, which is an answer, not a fault.
 * A command list could mean an earlier failure, so it still counts, unless it joins with `&&` or `;` and printed a count, which shows its last stage ran.
 * `||`, pipefail (in the command or the shell prefix) or other output still count.
 * shortcut: escaped `|` or spaces and quoted command names are not parsed, so such a call may count or be skipped wrongly. Parse the command with a shell lexer if that shows up.
 */
const isNoMatch = (command: string, text: string, prefix: string) =>
	/^\s*(?:(?:\d+|\(no output\))\s*)?Command exited with code 1\s*$/.test(untilExit(text)) &&
	!(/^\s*\d/.test(text) ? /\|\||(?<!&)&(?!&)|pipefail/ : /\|\||[;&\n]|pipefail/).test(`${afterCd(command)} ${prefix}`) &&
	NO_MATCH_LAST_STAGE.test(afterCd(command).split(/&&|;|\n/).at(-1) ?? "");

/** The tool and its error line (a codemode script's `Script error:` line, else the first line past its header) with quoted names, a name after `tier`, `tool` or `name`, and numbers cut out, so one fault gives one class. */
export function failureClass(toolName: string, content: Block[]): string {
	const text = textOf(content);
	const line =
		/^Script error:\s*(.+)$/m.exec(text)?.[1] ??
		/^Script failed:\s*(.+)$/m.exec(text)?.[1] ??
		text.split("\n").find((each) => each.trim() && !/^(Script (failed|error|completed)|Wall time|Output:)/.test(each.trim())) ??
		text.split("\n")[0] ??
		"";
	return `${toolName}: ${line.trim().replace(VARIABLE_PART, (part) => (/^[a-z]+ /.test(part) ? `${part.split(" ")[0]} _` : "_")).slice(0, CLASS_CHARS)}`;
}

type Entry = { failure: string; count: number; isNew: boolean; open: boolean; covered: boolean };

const noteText = (entries: Entry[]) =>
	[
		"Maintenance mode: failed tool calls since the last turn:",
		...entries.map(({ failure, count, isNew, open, covered }) => `- ${isNew ? "NEW " : ""}${failure} (x${count})${open ? ", not acted on" : covered ? ", covered" : ""}`),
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

/** One watcher call's cost, token counts, finding note lines per watcher and any failure. */
type WatcherCall = { cost: number; inputTokens: number; outputTokens: number; lines: Record<string, string[]>; failure: string | undefined };
type Model = NonNullable<ReturnType<ExtensionContext["modelRegistry"]["find"]>>;

const NAMES: WatcherName[] = ["maintenance", "memory"];
/** Each watcher's on, model and budget keys in pi-context/forks.json. */
const CONFIG = {
	maintenance: { on: "maintenanceWatcher", model: "watcherModel", budget: "watcherBudgetUsd" },
	memory: { on: "memoryWatcher", model: "memoryWatcherModel", budget: "memoryWatcherBudgetUsd" },
};

/** Asks the watcher model about one turn for the named watchers, records the call's usage for the session totals, and returns the call's cost, token counts, the note lines of each watcher's findings, and any failure. */
async function askWatcher(pi: ExtensionAPI, ctx: ExtensionContext, model: Model, names: WatcherName[], turn: string): Promise<WatcherCall> {
	const answer = await ctx.modelRegistry
		.streamSimple(model, { systemPrompt: watcherPrompt(names), messages: [{ role: "user", content: turn, timestamp: Date.now() }] }, { maxTokens: MAX_OUTPUT_TOKENS })
		.result();
	if (answer.usage) pi.appendUsage({ kind: "watcher", provider: model.provider, model: model.id, usage: answer.usage, note: names.join(", ") });
	const usage = { cost: answer.usage?.cost?.total ?? 0, inputTokens: answer.usage?.input ?? 0, outputTokens: answer.usage?.output ?? 0 };
	if (answer.stopReason === "error" || answer.stopReason === "aborted") return { ...usage, lines: {}, failure: answer.errorMessage ?? answer.stopReason };
	const text = answer.content.flatMap((block) => (block.type === "text" ? [block.text] : [])).join("");
	const lines = findingLines(text, names);
	return { ...usage, lines: lines ?? {}, failure: lines ? undefined : "the reply is not valid JSON" };
}

/** Asks the watcher model about one turn like askWatcher, returns a rejected call as a failure with no cost, and reports the call for each watcher. */
async function askAndReport(...args: Parameters<typeof askWatcher>) {
	const call = await askWatcher(...args).catch((error: unknown): WatcherCall => ({ cost: 0, inputTokens: 0, outputTokens: 0, lines: {}, failure: String(error) }));
	for (const [index, name] of args[3].entries()) reportCall(args[0], name, args[2], call, index, args[3].length);
	return call;
}

/** The `index`th of `count` even shares of `value`, each cut by `part`, the last taking the remainder so the shares sum to `value`. */
const shareOf = (value: number, index: number, count: number, part = (each: number) => each) =>
	index < count - 1 ? part(value / count) : value - part(value / count) * (count - 1);

/** Emits the `index`th watcher's share of a call (its model, outcome code, cost and counts split across the `count` watchers it served), never its turn or finding text. No call means the budget skipped it. */
function reportCall(pi: ExtensionAPI, watcher: WatcherName, model: { provider: string; id: string }, call?: WatcherCall, index = 0, count = 1) {
	const { cost = 0, inputTokens = 0, outputTokens = 0, lines = {}, failure = undefined } = call ?? {};
	const findings = lines[watcher]?.length ?? 0;
	const outcome = !call ? "budget" : failure ? "failed" : findings ? "findings" : "clean";
	const split = (value: number) => shareOf(value, index, count, Math.floor);
	pi.events.emit(WATCHER_EVENT, { watcher, model: `${model.provider}/${model.id}`, outcome, cost: shareOf(cost, index, count), inputTokens: split(inputTokens), outputTokens: split(outputTokens), findings });
}

type WatcherState = { spent: number; calls: number; recent: string[]; exhausted: boolean; missingNoted: boolean };
const RECENT_FINDINGS = 10;

/** Registers `/watcher`, which shows each watcher's state, spend, budget, call count and recent findings. */
function watcherCommand(pi: ExtensionAPI, { state, budget, watching }: ReturnType<typeof watcherBudgets>) {
	const summary = (ctx: ExtensionContext, name: WatcherName) => {
		const { spent, calls, recent, exhausted } = state[name];
		const problem = modelProblem(ctx, name);
		const status = exhausted ? "budget spent" : !watching(ctx, name) ? "off" : problem ? `blocked, ${problem}` : "on";
		const cap = budget(name) > 0 ? ` of $${budget(name).toFixed(2)}` : ", no cap,";
		const lines = recent.length ? recent : ["- no findings"];
		return [`${WATCHERS[name].label}: ${status}, $${spent.toFixed(4)} spent${cap} over ${calls} call${calls === 1 ? "" : "s"}`, ...lines].join("\n");
	};
	pi.registerCommand("watcher", {
		description: "Show each watcher's spend and recent findings",
		handler: async (_args, ctx) => ctx.ui.notify(NAMES.map((name) => summary(ctx, name)).join("\n\n"), "info"),
	});
}

/** The watcher's configured model and its name, the model undefined when it is unset or unknown. */
function resolveModel(ctx: ExtensionContext, name: WatcherName) {
	const configured = String(installedValue(CONFIG[name].model) ?? "");
	const [provider, ...id] = configured.split("/");
	return { configured, model: provider && id.length ? ctx.modelRegistry.find(provider, id.join("/")) : undefined };
}

/** Why the watcher has no model, naming its model setting, or undefined when it has one. */
function modelProblem(ctx: ExtensionContext, name: WatcherName) {
	const { configured, model } = resolveModel(ctx, name);
	const setting = `${WATCHERS[name].table}.watcher_model`;
	return model ? undefined : configured ? `${setting} ${configured} is not available` : `${setting} is not set`;
}

/** Each watcher's spend, model and budget, pushing a one-time note to `notices` when its model is missing or its budget is spent. */
function watcherBudgets(pi: ExtensionAPI, notices: string[]) {
	const state = Object.fromEntries(NAMES.map((name) => [name, { spent: 0, calls: 0, recent: [] as string[], exhausted: false, missingNoted: false }])) as Record<WatcherName, WatcherState>;
	/** The watcher's configured model, or undefined with a one-time notice when it is unset or unknown. */
	const watcherModel = (ctx: ExtensionContext, name: WatcherName) => {
		const { configured, model } = resolveModel(ctx, name);
		if (!(model || state[name].missingNoted)) notices.push(configured ? `${WATCHERS[name].label}: ${configured} is not available, so the watcher is off.` : missingModel(name));
		state[name].missingNoted ||= !model;
		return model;
	};

	const budget = (name: WatcherName) => Number(installedValue(CONFIG[name].budget) ?? 0);
	const exhaust = (name: WatcherName, skipped?: Model) => {
		if (skipped) reportCall(pi, name, skipped);
		if (!state[name].exhausted) notices.push(budgetReached(name));
		state[name].exhausted = true;
	};
	const watching = (ctx: ExtensionContext, name: WatcherName) =>
		installedValue(CONFIG[name].on) === true && (name === "memory" || maintenanceOn(ctx.cwd)) && !state[name].exhausted;

	/** The watchers whose even share of the call's most cost fits their budget, stopping each other one. */
	const affordable = (model: Model, names: WatcherName[], turn: string): WatcherName[] => {
		const most = maxCallCost(model.cost, [watcherPrompt(names), turn]) / names.length;
		const over = names.filter((name) => budget(name) > 0 && state[name].spent + most > budget(name));
		for (const name of over) exhaust(name, model);
		const kept = names.filter((name) => !over.includes(name));
		return over.length && kept.length ? affordable(model, kept, turn) : kept;
	};

	/** The calls to make for one turn: one per model, each with the watchers on it that are on and within budget. */
	const callsFor = (ctx: ExtensionContext, turn: string) => {
		const byModel = new Map<string, { model: Model; names: WatcherName[] }>();
		for (const name of NAMES) {
			const model = watching(ctx, name) ? watcherModel(ctx, name) : undefined;
			const key = model && `${model.provider}/${model.id}`;
			if (model && key) byModel.set(key, { model, names: [...(byModel.get(key)?.names ?? []), name] });
		}
		return [...byModel.values()].map(({ model, names }) => ({ model, names: affordable(model, names, turn) })).filter(({ names }) => names.length);
	};

	/** Adds the `index`th of `count` shares of the call to the watcher's spend and calls, stopping it at its budget, and returns its finding lines. */
	const charge = (name: WatcherName, call: WatcherCall, index: number, count: number) => {
		const lines = call.lines[name] ?? [];
		state[name].spent += shareOf(call.cost, index, count);
		state[name].calls++;
		state[name].recent = [...state[name].recent, ...lines].slice(-RECENT_FINDINGS);
		if (budget(name) > 0 && state[name].spent >= budget(name)) exhaust(name);
		return lines;
	};

	return { state, budget, charge, callsFor, watching };
}

/** Sends each lead user turn's delta in the background to each watcher that is on, one call per model, and returns a function that takes the note text their replies gave. */
function watchTurns(pi: ExtensionAPI) {
	const delta: string[] = [];
	let [userSpoke, settledSpoke, inFlight, settled] = [false, false, false, 0];
	const findings: string[] = [];
	const notices: string[] = [];
	const budgets = watcherBudgets(pi, notices);
	const { charge, callsFor } = budgets;
	watcherCommand(pi, budgets);

	pi.on("message_end", (event) => {
		const message = event.message as { role: string };
		if (message.role === "user") userSpoke = true;
		const line = deltaLine(message);
		if (line) delta.push(line);
	});

	/** Sends the delta up to the last settle when a user message came before it and no call is running, then checks again once the calls end. */
	const check = (ctx: ExtensionContext) => {
		if (inFlight) return;
		const [turn, spoke] = [delta.splice(0, settled).join("\n"), settledSpoke];
		[settled, settledSpoke] = [0, false];
		const calls = spoke ? callsFor(ctx, turn) : [];
		if (!calls.length) return;
		inFlight = true;
		const ask = ({ model, names }: (typeof calls)[number]) =>
			askAndReport(pi, ctx, model, names, turn).then((call) => {
				for (const [index, name] of names.entries()) findings.push(...charge(name, call, index, names.length));
				if (call.failure) notices.push(`${names.map((name) => WATCHERS[name].label).join(" and ")} call failed: ${call.failure}`);
			});
		detach(() =>
			Promise.all(calls.map(ask)).then(() => {
				inFlight = false;
				check(ctx);
			}),
		)();
	};

	pi.on("agent_before_settle", (_event, ctx) => {
		[settled, settledSpoke, userSpoke] = [delta.length, settledSpoke || userSpoke, false];
		check(ctx);
	});

	return () => [watcherNote(findings.splice(0)), ...notices.splice(0)].filter(Boolean).join("\n");
}

/** Failures by class, with how often each exact call, by hash, failed. */
type Pending = Map<string, { count: number; isNew: boolean; call: string; exact: Map<string, number>; open: boolean; noted: boolean }>;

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
	const watched = watchTurns(pi);
	let pending: Pending = new Map();

	const actOn = (toolName: string, input: Record<string, unknown> | undefined, details: unknown) => {
		dropRetried(pending, known, [exactCall(toolName, input), ...nestedCalls(details, "ok")]);
		const owned = owns(toolName, input) ? JSON.stringify(input) : "";
		const wrote = MEMORY_WRITE.test(toolName);
		const call = callOf(toolName, input);
		for (const [failure, each] of pending) {
			const covers = owned.includes(failure);
			if (covers) covered.add(failure);
			if (!(covers || wrote || each.call === call)) continue;
			each.open = false;
			if (each.noted && !covers) pending.delete(failure);
		}
	};

	/** Adds a failure to its class, counting a class an earlier note showed afresh. */
	const record = (failure: string, call: string, exact: string) => {
		const seen = pending.get(failure);
		const fresh = seen?.noted ? undefined : seen;
		const repeats = new Map(fresh?.exact);
		repeats.set(exact, (repeats.get(exact) ?? 0) + 1);
		pending.set(failure, { count: (fresh?.count ?? 0) + 1, isNew: seen?.isNew ?? !known.has(failure), call, exact: repeats, open: !covered.has(failure), noted: false });
		known.add(failure);
	};

	pi.on("tool_result", (event, ctx) => {
		if (!maintenanceOn(ctx.cwd)) return;
		const input = event.input as Record<string, unknown> | undefined;
		if (!event.isError) return actOn(event.toolName, input, event.details);
		const call = callOf(event.toolName, input);
		const command = event.toolName === "bash" ? String(input?.command ?? "") : "";
		const text = textOf(event.content as Block[]);
		if (isNoMatch(command, text, pi.getSettings().shellCommandPrefix ?? "")) return;
		const failure = command ? bashClass(command, text) : failureClass(event.toolName, event.content as Block[]);
		record(failure, call, nestedCalls(event.details, "error")[0] ?? exactCall(event.toolName, input));
	});

	pi.on("before_agent_start", () => {
		const turnNote = watched();
		const message = (content: string) => ({ message: { customType: "failure-watch", content, display: false } });
		if (!pending.size) return turnNote ? message(turnNote) : undefined;
		const entries = [...pending].map(([failure, each]) => ({ failure, ...each, isNew: each.isNew && !covered.has(failure) }));
		pending = new Map(entries.filter(({ open }) => open).map(({ failure, ...each }) => [failure, { ...each, isNew: false, noted: true }]));
		return message([noteText(entries.map((each) => ({ ...each, covered: covered.has(each.failure) }))), turnNote].filter(Boolean).join("\n\n"));
	});
}
