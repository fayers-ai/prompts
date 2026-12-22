// Adds the fork_list tool, which lists the session's running, queued and finished forks, one line each, or with a name shows one fork's recent activity.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { forkActivity } from "../transcript-view.ts";
import { retryNames, retryText } from "./retry.ts";
import { assertMayFork, withMembers } from "./session.ts";
import { elapsed, shortModel, tilde, tokens, type LiveView } from "../live-view.ts";
import { etaText, teamEta } from "../eta/key.ts";
import { readTable, type EtaTable } from "../eta/table.ts";
import { cacheLeftMs, cacheText, isLive, membersOf, recordMainTools, queuedRun, registryOf, type Registry, type Run } from "../registry.ts";

/** `prefix` and `value`, or "" without a value. */
const labelled = (prefix: string, value: string | number | undefined): string => (value ? `${prefix}${value}` : "");

/** The most finished forks the list shows, the latest first to end. */
const FINISHED_SHOWN = 5;

/** The activity lines shown for a fork by default. */
const ACTIVITY_LINES = 40;

/** The ETA words of a live fork: a team's own estimate and its members' together, else the fork's own. */
const liveEta = (run: Run, used: number, now: number, table: EtaTable | undefined): string => (run.role === "team" ? teamEta(table, { ...run, turnsUsed: used }, run.files ? membersOf(run.files) : [], now) : etaText(table, run.eta, used, now - run.startedAt));

/** "queued", with why the run waits when known. */
const queuedText = (run: Run & { waitsFor?: string }, registry: Registry): string => labelled("queued: ", run.waitsFor ? "waiting for stub build" : registry.queueReason?.(run)) || "queued";

/** One line for `run`: name, role, agent type and model, status, turns, elapsed time, task ETA, context size, cache time left, work ask, last tool call and worktree, each part only when known. */
function forkLine(run: Run & { waitsFor?: string }, view: LiveView, now: number, table: EtaTable | undefined, registry: Registry): string {
	const { turns, lastCall, context, lastRequestAt } = view.progress(run.id);
	const used = run.turnsUsed ?? turns;
	const left = cacheLeftMs({ ...run, lastRequestAt: lastRequestAt ?? run.lastRequestAt }, now);
	const size = context ?? run.context;
	const parts = [
		`${run.name} [${run.role}${labelled(" \u00b7 ", run.agent)} \u00b7 ${run.model ? shortModel(run.model) : "warm"}] ${isLive(run) && run.queued ? queuedText(run, registry) : run.state}`,
		run.queued ? "" : labelled("waits for ", run.waitsFor),
		labelled("", used && `${used} turn${used === 1 ? "" : "s"}`),
		elapsed((run.endedAt ?? now) - run.startedAt),
		isLive(run) ? liveEta(run, used, now, table) : "",
		labelled("ctx ", size && tokens(size)),
		left === undefined ? "" : cacheText(left),
		labelled("ask ", run.work?.replace(/\s+/g, " ")),
		labelled("last ", lastCall),
		labelled("", run.worktree && tilde(run.worktree) + labelled(" ", run.branch && `(${run.branch})`)),
	];
	return parts.filter(Boolean).join(" \u00b7 ");
}

/** The lines for the kept retries whose fork has no run in `registry`. */
const notStarted = (registry: Registry): string[] => {
	const known = new Set(registry.all().map((run) => run.name));
	return retryNames().filter((name) => !known.has(name)).map(retryText);
};

/** The activity of `run`, else the retry line for `name`, else an error. */
function named(name: string, run: Run | undefined, view: LiveView, lines: number | undefined): string {
	if (run) return forkActivity(run, view.pending(run.id), Math.max(1, lines ?? ACTIVITY_LINES));
	if (retryNames().includes(name)) return retryText(name);
	throw new Error(`no fork ${name}. Run fork_list for the fork names`);
}

export function registerForkList(pi: ExtensionAPI, view: LiveView, registry: Registry = registryOf()): void {
	pi.registerTool({
		name: "fork_list",
		label: "Fork list",
		description: "List the background forks of this session: running, queued and the latest finished, one line each with role, agent type, model, status, turns, elapsed time, task ETA, context size, cache time left, work ask, last tool call and worktree.",
		promptSnippet: "List the background forks and their state",
		parameters: Type.Object({
			name: Type.Optional(Type.String({ description: "A fork to show the recent activity of instead of the list: its latest prompts, steers it received, tool calls, results and text, then the steers it holds and has not received yet." })),
			lines: Type.Optional(Type.Number({ description: `How many activity lines to show. Default ${ACTIVITY_LINES}.` })),
		}),
		async execute(toolCallId, params, _signal, _onUpdate, ctx) {
			assertMayFork();
			recordMainTools(ctx, toolCallId);
			if (params.name) {
				const run = withMembers(registry.all()).find((candidate) => !candidate.stub && candidate.name === params.name);
				return { content: [{ type: "text", text: named(params.name, run, view, params.lines) }], details: {} };
			}
			const now = Date.now();
			const runs = registry.all().filter((run) => !run.stub);
			const finished = runs.filter((run) => !isLive(run)).sort((a, b) => (a.endedAt ?? 0) - (b.endedAt ?? 0));
			const hidden = Math.max(0, finished.length - FINISHED_SHOWN);
			const waiting = registry.waiting().map(queuedRun);
			const lines = [...runs.filter(isLive), ...waiting, ...finished.slice(hidden)].map((run) => forkLine(run, view, now, readTable(), registry));
			if (hidden) lines.push(`... ${hidden} older finished fork${hidden === 1 ? "" : "s"}`);
			lines.push(...notStarted(registry));
			return { content: [{ type: "text", text: lines.join("\n") || "no forks" }], details: {} };
		},
	});
}
