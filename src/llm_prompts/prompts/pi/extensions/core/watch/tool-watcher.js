// Runs a tool watcher as a `pi -p` child that exposes only its MCP tools. Keep it free of pi imports.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { errorMessage } from "../value/index.js";
import { childReplyReader, knownWork, maxCallCost, toolWatcherArgs, toolWatcherMcp, toolWatcherMessage, toolWatcherPrompt, watcherFindings, INVALID_JSON } from "../watcher/index.js";

const CHILD_TIMEOUT_MS = 120_000;
export const MAX_CHILD_TURNS = 10;
const STDERR_TAIL_CHARS = 300;
/** @type {Set<import("node:child_process").ChildProcess>} */
const children = new Set();

/**
 * The server names of the user's `<agentDir>/mcp.json`, or none when it cannot be read.
 * @param {string} agentDir
 */
const userServers = (agentDir) => {
	try {
		return Object.keys(JSON.parse(fs.readFileSync(path.join(agentDir, "mcp.json"), "utf8")).mcpServers ?? {});
	} catch {
		return [];
	}
};

/**
 * Runs the watcher as a `pi -p` child in `<agentDir>/pi-context/tool-watcher/<name>`, whose `.pi/mcp.json` exposes the MCP servers of its tools directly and turns off the user's other servers, and returns the child's usage, reply text and any failure. It stops a child that runs over CHILD_TIMEOUT_MS, MAX_CHILD_TURNS turns or `maxCost` when that is above zero, and then charges the most cost of a message in flight at the `rates`. PI_WATCHER_PI overrides the pi command.
 * @param {{ agentDir: string, watcher: import("../watcher/index.js").Watcher, model: string, rates: { input?: number, output?: number } | undefined, extensions: string[], cwd: string, lines: string[], turn: string, known: string, maxCost: number }} run
 */
async function runToolWatcher({ agentDir, watcher, model, rates, extensions, cwd, lines, turn, known, maxCost }) {
	const dir = path.join(agentDir, "pi-context", "tool-watcher", watcher.name);
	fs.mkdirSync(path.join(dir, ".pi"), { recursive: true });
	fs.writeFileSync(path.join(dir, ".pi", "mcp.json"), JSON.stringify(toolWatcherMcp(watcher, userServers(agentDir))));
	const message = toolWatcherMessage(cwd, lines, turn) + known;
	const args = toolWatcherArgs(watcher, model, extensions, message);
	const [command, ...prefix] = process.env.PI_WATCHER_PI ? [process.env.PI_WATCHER_PI] : [process.execPath, process.argv[1] ?? ""];
	const child = spawn(command ?? "pi", [...prefix, ...args], { cwd: dir, stdio: ["ignore", "pipe", "pipe"] });
	children.add(child);
	const reader = childReplyReader();
	let [stderr, stopped] = ["", ""];
	const stop = (/** @type {string} */ why) => {
		stopped ||= why;
		child.kill();
	};
	const timer = setTimeout(() => stop(`it ran over ${CHILD_TIMEOUT_MS / 1000} s`), CHILD_TIMEOUT_MS);
	child.stdout.setEncoding("utf8").on("data", (chunk) => {
		const { usage, turns } = reader.push(chunk);
		if (turns > MAX_CHILD_TURNS) stop(`it ran over ${MAX_CHILD_TURNS} turns`);
		else if (maxCost > 0 && usage.cost.total > maxCost) stop("it ran over its budget");
	});
	child.stderr.setEncoding("utf8").on("data", (chunk) => {
		stderr = (stderr + chunk).slice(-STDERR_TAIL_CHARS);
	});
	/** @type {string | undefined} */
	const failure = await new Promise((resolve) => {
		child.on("error", (/** @type {NodeJS.ErrnoException} */ error) => resolve(error.code ?? error.message));
		child.on("close", (code, signal) => resolve(stopped || (code ? `exit code ${code}` : signal ? `signal ${signal}` : undefined)));
	});
	clearTimeout(timer);
	children.delete(child);
	const reply = reader.end();
	if (failure && reply.inFlight) reply.usage.cost.total += maxCallCost(rates, [toolWatcherPrompt(watcher), message]);
	return { ...reply, failure: failure && [failure, stderr.trim()].filter(Boolean).join(": ") };
}

/** @typedef {import("../watcher/index.js").Watcher} Watcher */
/** @typedef {{ cost: number, inputTokens: number, outputTokens: number, found: Record<string, import("../watcher/index.js").Finding[]>, failure: string | undefined }} ToolWatcherCall */

/** Appends one JSON line for a reply with no findings to maintenance-watcher.log in the agent dir, with the raw reply capped. Never throws. @param {string} agentDir @param {string} raw */
function logBadReply(agentDir, raw) {
	try {
		fs.appendFileSync(path.join(agentDir, "maintenance-watcher.log"), `${JSON.stringify({ time: new Date().toISOString(), kind: INVALID_JSON, raw: raw.slice(0, 4000) })}\n`);
	} catch {
		// logging is best effort
	}
}

/**
 * Runs the watcher's child and returns its call with the child's usage, with a failed run or a reply that is not valid JSON as a failure.
 * @param {{ agentDir: string, extensions: string[] }} run
 * @param {Watcher} watcher
 * @param {string} model
 * @param {(usage: any) => void} appendUsage
 * @param {{ cwd: string, lines: string[], turn: string, known: string, maxCost: number, rates: { input?: number, output?: number } | undefined }} turn
 * @returns {Promise<ToolWatcherCall>}
 */
async function askToolWatcher(run, watcher, model, appendUsage, turn) {
	try {
		const { usage, text, texts, failure } = await runToolWatcher({ ...run, ...turn, watcher, model });
		if (usage.input || usage.output || usage.cost.total) appendUsage(usage);
		const found = failure ? undefined : [text, ...[...texts].reverse()].map((each) => watcherFindings(each, [watcher])).find(Boolean);
		if (!failure && !found) logBadReply(run.agentDir, text);
		return { cost: usage.cost.total, inputTokens: usage.input, outputTokens: usage.output, found: found ?? {}, failure: failure ?? (found ? undefined : INVALID_JSON) };
	} catch (error) {
		return { cost: 0, inputTokens: 0, outputTokens: 0, found: {}, failure: errorMessage(error) };
	}
}

/**
 * The follow-up that runs each tool watcher that runs after a watcher with finding lines, is on, has a model and can afford a call, one follow-up at a time, and returns each run's watcher and finding lines, none for a run that failed, and `follows` gives the tool watchers that run after a watcher, pushing each failure to `failures`. It records each child's usage with `pi.appendUsage`, reports each call, charges it to its watcher, adds the text of each context source it names to the child's message, and stops each running child on session shutdown, starting none after it, even one whose context sources are still being read.
 * @template {{ cwd: string }} C
 * @template {{ provider: string, id: string, cost?: { input?: number, output?: number } }} M
 * @param {{ appendUsage: (entry: any) => void, on: (event: "session_shutdown", handler: () => void) => void }} pi
 * @param {{ watching: (ctx: C, watcher: Watcher) => boolean, watcherModel: (ctx: C, watcher: Watcher) => M | undefined, charge: (watcher: Watcher, call: ToolWatcherCall, index: number, count: number) => string[], affordable: (model: M, watchers: Watcher[], turn: string, known?: string, prompt?: string) => Watcher[], stateOf: (name: string) => { spent: number }, running?: Set<string>, refresh?: (ctx: C) => void }} budgets
 * @param {() => Watcher[]} registry
 * @param {(pi: any, watcher: string, model: M, call: ToolWatcherCall) => void} report
 * @param {() => { agentDir: string, extensions: string[] }} run
 */
export function toolFollowUp(pi, { watching, watcherModel, charge, affordable, stateOf, running, refresh }, registry, report, run) {
	let [queue, ended] = [Promise.resolve(), false];
	pi.on("session_shutdown", () => {
		ended = true;
		for (const child of children) child.kill();
	});
	const toolWatchers = (/** @type {C} */ ctx, /** @type {Watcher} */ after) => registry().filter((each) => each.after === after.name && !each.dry && watching(ctx, each));
	/** @type {(ctx: C, after: Watcher, lines: string[], turn: string, failures: string[]) => Promise<{ watcher: Watcher, lines: string[] }[]>} */
	const followUp = async (ctx, after, lines, turn, failures) => {
		const tooled = lines.length && !ended ? toolWatchers(ctx, after) : [];
		const asked = await Promise.all(
			tooled.map(async (watcher) => {
				const [model, known] = [watcherModel(ctx, watcher), await knownWork([watcher], turn)];
				return model && affordable(model, [watcher], toolWatcherMessage(ctx.cwd, lines, turn), known, toolWatcherPrompt(watcher)).length ? [{ watcher, model, known }] : [];
			}),
		);
		const runs = await Promise.all(
			asked.flat().map(async ({ watcher, model, known }) => {
				if (ended) return [];
				const appendUsage = (/** @type {any} */ usage) => pi.appendUsage({ kind: "watcher", provider: model.provider, model: model.id, usage, note: watcher.name });
				const maxCost = watcher.budget > 0 ? watcher.budget - stateOf(watcher.name).spent : 0;
				running?.add(watcher.name);
				refresh?.(ctx);
				try {
					const call = await askToolWatcher(run(), watcher, `${model.provider}/${model.id}`, appendUsage, { cwd: ctx.cwd, lines, turn, known, maxCost, rates: model.cost });
					report(pi, watcher.name, model, call);
					const own = charge(watcher, call, 0, 1);
					if (call.failure) failures.push(`${watcher.label} call failed: ${call.failure}`);
					return [{ watcher, lines: call.failure ? [] : own }];
				} finally {
					running?.delete(watcher.name);
					refresh?.(ctx);
				}
			}),
		);
		return runs.flat();
	};
	/** @type {((...args: Parameters<typeof followUp>) => ReturnType<typeof followUp>) & { follows: typeof toolWatchers }} */
	const queued = Object.assign((/** @type {Parameters<typeof followUp>} */ ...args) => {
		const next = queue.then(() => followUp(...args));
		queue = next.then(() => undefined, () => undefined);
		return next;
	}, { follows: toolWatchers });
	return queued;
}
