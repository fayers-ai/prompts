// Adds the fork tool, which runs a delegate on a copy of this session that shares its prompt cache, or a cold worker on a cheaper model. A writer works in a git worktree, or the worktree a workspace provider makes for a non-git workspace root, and lands its commits through the merge queue, except in that workspace worktree and in a linked worktree it got as target, where it works in place. fork_resume with role writer turns a finished reader into a writer.
// Config: llmPrompts.forks in pi settings: mcpProxy (unset: a fork uses main's MCP servers, except a warm fork a reload resumed, which starts its own; true: always main's; false: a warm fork starts its own), privateNames (regex of names a writer's commits may not land with), memoryMax and cpuQuota (systemd limits of one fork and its processes, defaulting to a quarter of the host's memory and half its cores), totalCpuQuota (systemd limit of all forks together, default half the cores) and threads (default for OMP_NUM_THREADS and the other BLAS thread variables in a fork, default 4, a value set in the environment wins), readMcp (array of {tool, argsMatch?}: extra MCP tools, as globs, a delegate may call when each argsMatch regex matches the whole of that string argument), checkInMinutes and checkInTurns (see background.ts)
// Config: agent-role-variants.json in the pi agent directory, written by fai-prompts install (the models and efforts per role that the fork tool's agent param picks from)
// Config: pi-context/forks.json in the pi agent directory (its `measured` key holds the cutoffs and call counts that forks/measure/measured.ts fits from recent fork sessions), written by fai-prompts install from `max_live` under `[forks]` in config.toml (most writer and team forks that run at once, default 10: more wait in a queue), `max_readers` under `[forks]` (most forks of a role that does not write that run at once, default 10), `maxWork` from `max_in_flight` under `[work]` (most user asks in progress at once in one session, default 3), and `maxFileLines` from `max_file_lines` under `[quality]` (a writer task header lists the files the task names that are near this line limit or over it, except test files that match `testPath`, and `maxGrownFileLines` is the 10% larger limit for a file that already exists). Its `projects` map, from `[projects."<path>"]` tables, holds per-directory `maxWork`, `maxFileLines` and `maxGrownFileLines` for the longest path holding the cwd or file. `warmForkMaxTokens` and `resumeRewindTokens` come from `[tuning]` (the context size over which a fork starts cold, default 60000, and at which a resumed fork is told to rewind, default 48000)
// Env: PI_CONTEXT_CHILD (set in a delegate, which cannot fork unless its role is team), PI_CONTEXT_ROLE, PI_CONTEXT_RUN_ID and PI_CONTEXT_FORK_MODE (set for a delegate: warm, cold, from or resume), PI_CONTEXT_WORKTREE (set for a writer: its worktree, for hooks that resolve the session repo), PI_CONTEXT_MEMBERS_FILE (set for a team: the file where its registry writes its members' state), PI_CONTEXT_SLOTS_DIR (the fork slot files the root session and its delegates share, so the fork limit counts every delegate in the tree), PI_CACHE_RETENTION (set to short for a delegate other than a team, so its prompt cache lives five minutes)
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { Usage } from "@earendil-works/pi-ai";
import { type AgentToolResult, defineTool, type ExtensionAPI, type ExtensionContext, type ExtensionToolContext, type SessionEntry } from "@earendil-works/pi-coding-agent";
import { setFlagResumer } from "./wake.ts";
import { type Static, Type } from "typebox";
import { assertNotPaused, sendOrHold } from "./pause/index.ts";
import { detach } from "../core/detached.js";
import { errorMessage } from "../core/value/index.js";
import { Background, type Pool, RESULTS_TYPE } from "./background.ts";
import { savedRunsBefore } from "./run-saves.ts";
import { type Priority, loadPerCore, PRIORITY_PARAM, sharedSlotsDir, Slots } from "./forks/slots.ts";
import { describeMain, readBridgeConfig } from "./bridge.ts";
import { checkoutOf } from "./forks/dir/checkout.ts";
import { assertNoLiveWriter, inPlaceCheckout } from "./forks/dir/in-place.ts";
import { awaitStub, lockStub, stubQueued, unlockStub } from "./forks/cache/stub-lock.ts";
import { publishFirstWorker } from "./forks/cache/first-worker.ts";
import { forkName, stubWaiters } from "./forks/cache/stub-waiters.ts";
import { warmMark } from "./forks/cache/cache-life.ts";
import { clearRetry, keepFailedStart, takeRetry } from "./forks/retry.ts";
import { continueTree } from "./resume/tree.ts";
import { createWorktree, dropIfClean, land, type Landing, type Worktree, workspaceProvider } from "./merge.ts";
import { declaredRole, expandHome, forwardCall, isTeam, type Role, ROLES } from "./roles.ts";
import { startReason } from "./start-reason.ts";
import { autoResumes, cacheLeftMs, cacheRetentionOf, canResume, claimStart, continuesCancelled, type ForkMode, isLive, MAIN_TOOLS_WAKE, mainToolsContext, queueNote, recordMainTools, registryOf, restartsCold, type Run, runsElsewhere, slotDeadline, thousands } from "./registry.ts";
import type { Turn } from "./runner.ts";
import { stateDir } from "./state/dir.ts";
import { branchOf } from "./branch.ts";
import { budgetTurns, startTurns, TURNS_PARAM, watchBudget } from "./forks/budget.ts";
import { startContext, watchContext } from "./forks/steer/context-trim.ts";
import { watchInherited } from "./forks/steer/inherited-compact.ts";
import { repeatNote, withWorkKeyHint, workKeyHint } from "./forks/steer/work-hint.ts";
import { cacheKeyOf } from "./forks/cache/warmup.ts";
import { resolveAgent, withAgentSkills } from "./forks/agent.ts";
import { resolveModel, seedEntries, withNamedRefs } from "./forks/seed.ts";
import { maxReaders, QUEUED_ENTRIES, SUMMARY_USAGE_FILE, type Summarize, coldLabel, forkSettings, idleResumeMax, maxLive, proxiesMcp, resumeRewind, summarizeSession, trimContext, warmMax } from "./forks/settings.ts";
import { AGENT_TYPE, STUB_SOURCE, agentOf, coldStubHash, stubRole, stubsDir, sweepFinished } from "./forks/stub.ts";
import { type DelegateOptions, newRunId, runDelegate } from "./forks/delegate.ts";
import { assertInside, providerWorkspace, assertStarted, assertMayFork, assertMayStart, copySession, finishedRun, homeOf, liveMember, resumeTree, sameDir, steerTarget, withMembers, worktreesRoot } from "./forks/session.ts";
import { COLD_SUMMARY_HEAD, pastSummary, summaryCache } from "./forks/summary.ts";
import { cancelTool, registerStaffed, steerTool } from "./forks/steer/staffed.ts";
import { liveDir } from "./forks/dir/live.ts";
import { missingHint } from "./forks/dir/removed.ts";
import { forkParamsOf } from "./forks/params.ts";
import { startEta } from "./eta/key.ts";
import { readTable } from "./eta/table.ts";
import { tierRefusal } from "./forks/tier/guard.ts";
import { installedSetting, installedValue } from "./installed.ts";
import { sessionWork } from "../work.ts";
import { measuredCalls, modelKey, warmCutoff } from "./forks/measure/measured.ts";
import { cachedHint, freshStartCost, priceOf, savedPrice, startCosts } from "./forks/price.ts";
import { describeLanding, endOf, readText, replyEvent, replyOf, report, sessionEntriesOf, textOf, worktreeLine } from "./forks/report.ts";

export function registerFork(pi: ExtensionAPI, command?: string[], background = new Background(pi), summarize: Summarize = summarizeSession) {
	const registry = registryOf();
	const summaryOf = summaryCache(summarize);
	const memberLoad = isTeam() ? () => (pools.writer.members === 0 ? 0 : loadPerCore()) : undefined, pools: Record<Pool, Slots> = { writer: new Slots(maxLive, undefined, memberLoad), reader: new Slots(maxReaders, path.join(sharedSlotsDir(), "readers")) }, poolOf = (role: Role): Pool => (role.writes ? "writer" : "reader"), slotsOf = (role: Role, pool = poolOf(role)) => pools[pool];
	const poolOfRun = new Map<string, { pool: Pool; deadline: number }>();
	registry.queueReason = (run) => { const queued = poolOfRun.get(run.id); return queued && pools[queued.pool].waitReason(run.role === "team", run.priority ?? "normal", queued.pool, queued.deadline, run.id); };
	if (background.capacity) background.capacity.live = (pool) => pools[pool].live;

	/** Starts the delegate of a registered run in the background, which reports its end to `background`. */
	function startRun(ctx: ExtensionToolContext, run: { id: string; name: string; ref: string; role: Role; tree?: Worktree; workspace?: string; createdWorkspace?: boolean; target?: string; model?: string; files: string; reloaded?: boolean; mode: ForkMode; pool?: Pool }, first: Pick<DelegateOptions, "entries" | "message" | "resume" | "stagger" | "stub"> & { summaryAt?: number }) {
		const { id: runId, name, ref, tree } = run;
		const merged: { landing?: Landing; waited?: string } = {};
		const runSignal = background.track(runId);
		const onTurn = tree && (async (turn: Turn) => {
			if (turn.error) return;
			registry.update(runId, { state: "landing" });
			merged.landing = await land({ tree, first: replyEvent(turn), privateNames: forkSettings(pi).privateNames, signal: runSignal, rebase: isTeam() });
		});
		const forward = process.env.PI_CONTEXT_CHILD ? readBridgeConfig(process.env.PI_CONTEXT_CHILD) : undefined;
		const mcpFor = (model?: string) => !forward && (model || run.role.name === "team" || proxiesMcp(forkSettings(pi).mcpProxy, run.reloaded)) ? async (tool: string, args: unknown) => {
			const mainTools = await mainToolsContext(() => sendOrHold(pi, { customType: "pi-context-main-tools", content: MAIN_TOOLS_WAKE, display: false }, { deliverAs: "steer", triggerTurn: true }));
			if (!mainTools) return { content: [{ type: "text" as const, text: "Main has not run a tool since its reload, so it cannot run this MCP call yet, so retry in a minute." }], isError: true };
			const { result, isError } = await forwardCall(mainTools.callId, tool, args, () => mainTools.ctx.executeTool(tool, args, { signal: runSignal }));
			return { content: result.content, details: result.details, structuredContent: result.structuredContent, isError };
		} : undefined;
		const entry = { pool: run.pool ?? poolOf(run.role), deadline: slotDeadline(registry.get(runId), run.mode, registry.all()) ?? Number.POSITIVE_INFINITY };
		poolOfRun.set(runId, entry);
		if (slotsOf(run.role, run.pool).full(run.role.name === "team", registry.get(runId)?.priority)) {
			fs.mkdirSync(run.files, { recursive: true, mode: 0o700 });
			fs.writeFileSync(path.join(run.files, QUEUED_ENTRIES), JSON.stringify(first.entries ?? []), { mode: 0o600 });
			registry.update(runId, { files: run.files, queued: { message: first.message, resume: Boolean(first.resume), ...(first.summaryAt !== undefined && { summaryAt: first.summaryAt }), mode: run.mode, ...(run.model && { model: run.model }) }, queuedAt: (run.reloaded && registry.get(runId)?.queuedAt) || Date.now() });
		}
		const started = { child: false };
		let spawned!: () => void;
		const live = new Promise<void>((resolve) => { spawned = resolve; });
		const running = slotsOf(run.role, run.pool).run(async () => { const writeUsage = (usage: Usage) => { fs.mkdirSync(run.files, { recursive: true, mode: 0o700 }); fs.writeFileSync(path.join(run.files, SUMMARY_USAGE_FILE), JSON.stringify(usage), { mode: 0o600 }); }; const delegate = { ...first, message: first.summaryAt === undefined ? first.message : `${first.message.slice(0, first.summaryAt)}${pastSummary(await summaryOf(ctx, sessionEntriesOf(run.files, Boolean(run.model)), writeUsage))}${first.message.slice(first.summaryAt)}` }; if (registry.get(runId)?.queued) { registry.update(runId, { queued: undefined, startedAt: Date.now() }); fs.rmSync(path.join(run.files, QUEUED_ENTRIES), { force: true }); } const start = await claimStart({ run: registry.get(runId), mode: run.mode, entries: delegate.entries, message: delegate.message, model: run.model, lead: () => ({ entries: seedEntries(branchOf(ctx.sessionManager), ""), tokens: ctx.getContextUsage()?.tokens ?? 0 }), warmCheaper: (tokens) => tokens <= warmCutoff(modelKey(ctx), run.role.name) && !((costs) => costs && costs.cold < costs.warm)(startCosts(priceOf(ctx), tokens, run.role.writes, measuredCalls(modelKey(ctx), run.role.name))), coldModel: ctx.model && `${ctx.model.provider}/${ctx.model.id}:${pi.getThinkingLevel()}`, idleResumeTokens: delegate.message.includes("Task: ") ? idleResumeMax() : undefined, summarize: (entries) => summaryOf(ctx, run.mode === "resume" ? sessionEntriesOf(run.files, Boolean(run.model)) : entries, writeUsage), coldMessage: (summary) => `${delegate.message.slice(0, delegate.message.indexOf("Task: ")).replace(/^Your context is .*\n/m, "")}${!summary ? "" : run.mode === "resume" ? pastSummary(summary) : `${COLD_SUMMARY_HEAD}${summary}\n\n`}Task: ${withNamedRefs(branchOf(ctx.sessionManager), registry.get(runId)?.task ?? "", [])}` }); if (start.converted === "cold") registry.update(runId, { model: start.model }); merged.waited = registry.get(runId)?.queuedAt === undefined ? undefined : queueNote(registry.get(runId)?.queuedAt ?? Date.now(), Date.now(), start.converted); return runDelegate(pi, ctx, { role: run.role, name, ...delegate, ...start, resume: delegate.resume && start.converted !== "cold", signal: runSignal, command, runId, mcp: mcpFor(start.model ?? run.model), forward, worktree: tree?.path ?? run.workspace ?? (run.role.writes ? (run.target ?? homeOf(ctx)) : undefined), repo: tree?.repo, cwd: run.workspace ?? run.target, files: run.files, keep: () => registry.get(runId)?.state === "lost", continuable: true, onChild: (child) => (Object.assign(started, { child: true }), spawned(), background.attach(runId, child), watchBudget(registry, runId, child), start.mode === "warm" && watchInherited(child, ctx.getContextUsage()?.tokens ?? 0, run.role.writes), watchContext(registry, runId, child, trimContext(), startContext(registry, runId, start.mode, ctx.getContextUsage()?.tokens ?? 0))), onWarmup: (waiting) => background.view?.note(runId, waiting ? "waiting for cache" : undefined), onTurn }); }, runSignal, run.role.name === "team", entry.deadline, registry.get(runId)?.priority, runId);
		background.follow(runId, running);
		const onEnd = async (turn: Awaited<typeof running>) => {
			const current = registry.get(runId);
			if (!current || !isLive(current) || runSignal.aborted) return;
			const end = { ...endOf(ref, turn, merged.landing), lastRequestAt: turn.lastRequestAt, context: turn.context };
			const text = turn.error ?? replyOf(turn);
			const proceeds = end.state === "done" || end.state === "found-it";
			const merge = merged.landing && tree ? `[merge: ${describeLanding(merged.landing, tree)}]` : tree && (await dropIfClean(tree)) ? "[merge: worktree removed: clean]" : undefined;
			const { next, nextWork, nextTurns, nextPriority } = registry.get(runId) ?? current;
			const kept = next !== undefined && !proceeds && `[queued task kept: ${next}]`;
			const note = [merged.waited, merge, kept, turn.cacheMiss].filter(Boolean).join(" ") || undefined;
			background.finish(ctx, runId, end, turn.error ?? turn.reply ?? text, note, turn.usage);
			const ended = registry.get(runId);
			if (!(ended?.stub && ended.state === "done")) pi.appendEntry("result-cap", { ref: end.ref, text: merged.landing?.state === "escalated" && tree ? `${text}\n[merge: ${describeLanding(merged.landing, tree, true)}]` : text });
			if (next !== undefined && proceeds) await continueRun(ctx, name, next, `next-${newRunId()}`, false, nextWork, nextTurns, nextPriority);
		};
		const onFail = async (error: unknown) => {
			if (registry.get(runId)?.state === "cancelled") fs.rmSync(path.join(run.files, QUEUED_ENTRIES), { force: true });
			if (registry.get(runId)?.state === "lost" || runSignal.aborted) return;
			if (registry.get(runId)?.queued) fs.rmSync(path.join(run.files, QUEUED_ENTRIES), { force: true });
			const removed = tree && (await dropIfClean(tree));
			const unused = run.workspace && run.createdWorkspace && !started.child && (await workspaceProvider()?.remove(run.workspace).then(() => true, () => false));
			background.finish(ctx, runId, { state: "failed", queued: undefined }, errorMessage(error), removed ? "[merge: worktree removed: clean]" : run.workspace && !unused ? `[workspace kept: ${run.workspace}]` : undefined);
		};
		detach(() => running.then(onEnd, onFail).catch((error) => report(ctx, error)).finally(() => { if (poolOfRun.get(runId) === entry) poolOfRun.delete(runId); }))();
		/** Settles with why the run ended before its child started, or undefined once the child is live or the run waits in the queue. */
		return registry.get(runId)?.queued ? Promise.resolve(undefined) : Promise.race([live.then(() => undefined), running.then((turn) => turn.error, errorMessage)]);
	}

	type ForkTask = { name: string; task: string };
	const failTask = (ctx: ExtensionContext, role: string | undefined, { name, task }: ForkTask, error: unknown) => {
		const id = newRunId();
		registry.start({ id, name, role: role ?? "reader", state: "running", task, cwd: ctx.cwd, startedAt: Date.now() });
		background.finish(ctx, id, { state: "failed" }, errorMessage(error));
	};

	const forkParams = forkParamsOf();
	const forkTool = defineTool({
		name: "fork",
		label: "Fork",
		description:
			`Run a delegate on a copy of this session, so it knows everything you know and reuses the prompt cache. Give it one self-contained task. A reader (the default) only reads. A writer works in its own git worktree and its commits are rebased, tested and fast-forwarded onto the current branch. A writer can only work in its own worktree, so give each branch its own writer. With branch, and optionally base (a ref, default the push remote's tip of the current branch, else its default branch, never unpushed local commits), the writer starts on that new branch from the base, or on a kept local branch the base contains. A kept local branch with commits the base lacks is renamed to <branch>-backup. A branch already on origin without base continues from its origin tip, and the writer pushes back to it. A base equal to branch continues a kept local branch from its local tip. A pushed branch lands by that push, unpushed commits escalate, and nothing lands on the current branch. Use it for one PR per writer. target points either role at another directory, and a writer with target and no branch works in that checkout. When that target is a linked git worktree, the writer works in place in it, with no worktree of its own. Its commits stay on that worktree's branch, nothing lands, and the worktree and branch are never removed. A second live writer is refused there. A writer whose directory is not a git checkout writes in place, and nothing lands, unless git checkouts other than linked worktrees lie within two levels below it. One such checkout becomes the target. Several make the fork refuse and name them to pass as target. A workspace root that a registered workspace provider claims gets the provider's worktree instead, and nothing lands there either. It returns at once and the result arrives as a message when the delegate calls reply and the work has landed. from runs on a copy of a finished fork's session instead. A session over ${warmMax()} tokens of context starts the fork cold on the same model with a summary instead of a copy. A cold worker (model, no from) starts on a copy of a stub kept for its model, effort and role, which the first one builds. An urgent one starts without the stub while another fork builds it.`,
		promptSnippet: "Run a read-only or worktree-writing delegate on a copy of this session in the background",
		parameters: forkParams,
		async execute(toolCallId, given, signal, _onUpdate, ctx): Promise<AgentToolResult<unknown>> {
			const params = { ...given, ...(given.branch?.trim() === "" && { branch: undefined }), ...(given.base?.trim() === "" && { base: undefined }) };
			recordMainTools(ctx, toolCallId);
			assertNotPaused();
			assertMayFork(ctx, params.work);
			if (!ctx.model) throw new Error("Cannot fork without a model.");
			sweepFinished();
			if (params.mode !== undefined && (params.model !== undefined || params.from !== undefined)) throw new Error(`mode cold starts on your model: drop ${params.model !== undefined ? "model" : "from"}`);
			if (params.from !== undefined && params.model !== undefined) throw new Error("from runs at the source's model and effort: drop model");
			if (params.from !== undefined) registry.unarchive(params.from);
			const source = (params as { [STUB_SOURCE]?: Run & { files: string } })[STUB_SOURCE] ?? (params.from === undefined ? undefined : finishedRun(withMembers(registry.all()), params.from));
			if (source) await background.ended(source.id);
			const role: Role = withAgentSkills(ROLES[params.role ?? (source?.role as keyof typeof ROLES | undefined) ?? "reader"], agentOf(params));
			assertMayStart(role);
			const repeat = repeatNote(registry.all(), params.work);
			const base = homeOf(ctx);
			const name = forkName(registry, params.name, (params as { [STUB_SOURCE]?: Run })[STUB_SOURCE] !== undefined, params.task);
			const inherited = source && (source.target ?? source.cwd);
			const targetPath = params.target ?? (inherited && (source?.target !== undefined && !fs.existsSync(path.resolve(base, expandHome(inherited))) ? source.cwd : inherited));
			const dir = path.resolve(base, expandHome(targetPath ?? "."));
			if (!fs.existsSync(dir)) throw new Error(`target ${targetPath} does not exist${missingHint(registry.all(), dir)}`);
			const checkout = await checkoutOf(dir, role.writes, params.target !== undefined && params.branch === undefined, params.base !== undefined);
			const inPlace = role.writes ? inPlaceCheckout(checkout, params) : undefined;
			if (inPlace) assertNoLiveWriter(registry.all(), inPlace, name);
			const home = role.writes ? (checkout ?? (targetPath === undefined ? base : dir)) : targetPath === undefined ? base : dir;
			if (isTeam() && role.writes && params.branch === undefined) assertInside(base, home);
			const target = sameDir(home, ctx.cwd) ? undefined : home;
			const entries = seedEntries(branchOf(ctx.sessionManager), toolCallId);
			const mainTokens = ctx.getContextUsage()?.tokens ?? 0;
			const costs = !source && !params.model && params.mode === undefined ? startCosts(priceOf(ctx), mainTokens, role.writes, measuredCalls(modelKey(ctx), role.name)) : undefined;
			const limit = warmCutoff(modelKey(ctx), role.name);
			const tooLarge = !source && !params.model && (params.mode === "cold" || mainTokens > limit || (costs !== undefined && costs.cold < costs.warm));
			const model = source ? source.model : tooLarge ? `${ctx.model.provider}/${ctx.model.id}:${pi.getThinkingLevel()}` : params.model && resolveModel(params.model, undefined, ctx.modelRegistry.getAvailable());
			const runId = newRunId();
			const eta = startEta({ role: role.name, agent: agentOf(params), model: model ?? modelKey(ctx), own: { branch: params.branch } }, params.work ? sessionWork(ctx).find((row) => row.key === params.work)?.type : undefined, installedValue("branchTypes"), readTable(), params.task);
			const ref = `rc-fork-${name}-${toolCallId}`;
			const cold = tooLarge ? `fork ${name} cold on ${model} with a summary${params.mode === "cold" ? "" : mainTokens > limit ? `: context over ${limit} tokens` : ": cheaper than a copy"}` : params.model && model ? coldLabel(name, params.model, model) : undefined;
			const hint = source ? undefined : cachedHint(registry.all(), role.name, target ?? ctx.cwd, (run) => savedPrice(ctx, run), freshStartCost(ctx, role, params.task, model));
			let [queued, busy] = [false, false];
			const files = stateDir(undefined, randomUUID());
			const launch = async (summary?: string, cancelled?: AbortSignal, summaryUsage?: Usage) => {
				if (cancelled?.aborted) return false;
				if (source) copySession(source.files, files, Boolean(source.model));
				const tree = role.writes && checkout && !inPlace ? await createWorktree(home, worktreesRoot(), name, params).catch((error: unknown) => { throw keepFailedStart(name, params, files, error); }) : undefined;
				const workspace = role.writes && !checkout && (await workspaceProvider()?.claims(dir)) ? await workspaceProvider()!.create(dir, name).catch((error: unknown) => { throw keepFailedStart(name, params, files, error); }) : undefined;
				if (cancelled?.aborted) {
					if (tree) await dropIfClean(tree);
					if (workspace) await workspaceProvider()!.remove(workspace.path).catch(() => undefined);
					fs.rmSync(files, { recursive: true, force: true });
					return false;
				}
				if (summaryUsage) {
					fs.mkdirSync(files, { recursive: true, mode: 0o700 });
					fs.writeFileSync(path.join(files, SUMMARY_USAGE_FILE), JSON.stringify(summaryUsage), { mode: 0o600 });
				}
				const placed = { worktree: tree?.path ?? workspace?.path ?? inPlace, branch: tree?.branch, tree };
				clearRetry(name);
				if (tooLarge) registry.update(runId, placed);
				else registry.start({ id: runId, name, role: role.name, cacheRetention: cacheRetentionOf(role.name), held: background.takeWaiting(name), ...(source && { from: source.from ?? source.name, cacheKey: cacheKeyOf(files) }), agent: agentOf(params), model, eta, ...((params.branch || params.base) && { own: { branch: params.branch, base: params.base } }), state: "running", task: params.task, work: params.work, turnLimit: startTurns(role.name, params.turns), priority: params.priority, ...placed, target, cwd: ctx.cwd, startedAt: Date.now() });
				const message = `${worktreeLine(tree, role.writes ? (workspace?.path ?? home) : undefined, params.task, role.name === "team")}${summary ? `Summary of the session you fork from:\n${summary}\n\n` : ""}Task: ${withNamedRefs(branchOf(ctx.sessionManager), params.task, source || tooLarge || params.model ? [] : entries)}`;
				const queued = slotsOf(role).full(role.name === "team", params.priority);
				startRun(ctx, { id: runId, name, ref, role, tree, workspace: workspace?.path, createdWorkspace: Boolean(workspace), target, model, files, mode: tooLarge || params.model !== undefined || STUB_SOURCE in params ? "cold" : source ? "from" : "warm" }, { entries, message, resume: Boolean(source) });
				return queued;
			};
			if (tooLarge) {
				signal?.throwIfAborted();
				busy = slotsOf(role).full(role.name === "team", params.priority);
				clearRetry(name);
				registry.start({ id: runId, name, role: role.name, cacheRetention: cacheRetentionOf(role.name), model, eta, files, ...((params.branch || params.base) && { own: { branch: params.branch, base: params.base } }), state: "running", held: background.takeWaiting(name), task: params.task, work: params.work, turnLimit: startTurns(role.name, params.turns), priority: params.priority, target, cwd: ctx.cwd, worktree: inPlace, startedAt: Date.now() });
				const cancelled = background.track(runId);
				const onFail = (error: unknown) => !cancelled.aborted && background.finish(ctx, runId, { state: "failed" }, errorMessage(error));
				let summaryUsage: Usage | undefined;
				detach(() => summaryOf(ctx, entries, (usage) => (summaryUsage = usage)).then((summary) => launch(summary, cancelled, summaryUsage)).catch(onFail))();
			} else queued = await launch();
			return { content: [{ type: "text", text: [`${queued ? "queued" : "started"} ${cold ?? `fork ${name}`} (background)${queued ? `: starts when ${slotsOf(role).overloaded && params.priority !== "urgent" ? "the machine load drops" : "a running fork finishes"}, at ${params.priority ?? "normal"} priority` : busy ? ": no slot is free now, so it may wait for one once its summary is built" : ""}`, hint, repeat].filter(Boolean).join("\n") }], details: { name, runId } };
		},
	});
	/** Starts a cold worker as a copy of the stub shared by the cold workers of its model, effort, role, main checkout and prompt files, in main or a team. The first worker without one, or whose stub went unused past `CACHE_LIFE_MS`, starts at once and publishes its own session prefix as the stub under a lock file, and the others, in any session, wait for it to be published, except an urgent one, or one whose pool has a free slot while that worker queues, which starts cold without it. */
	const coldTool = {
		...forkTool,
		async execute(toolCallId: string, params: Static<typeof forkParams>, signal: AbortSignal | undefined, onUpdate: Parameters<typeof forkTool.execute>[3], ctx: Parameters<typeof forkTool.execute>[4]): Promise<AgentToolResult<unknown>> {
			if (params.agent === undefined && params.role === "writer" && params.model === undefined && params.from === undefined && params.mode === undefined && (!process.env.PI_CONTEXT_CHILD || isTeam())) {
				try {
					resolveAgent(DEFAULT_WRITER_AGENT);
					params = { ...params, agent: DEFAULT_WRITER_AGENT };
				} catch {
					// No installed worker@sonnet: the writer stays a warm fork.
				}
			}
			if (installedSetting("requireTier") && (params as { [AGENT_TYPE]?: string })[AGENT_TYPE] === undefined) {
				const refusal = tierRefusal(params, !process.env.PI_CONTEXT_CHILD || isTeam());
				if (refusal) throw new Error(refusal);
			}
			if (params.agent !== undefined) {
				const clash = (["model", "from", "mode"] as const).find((key) => params[key] !== undefined);
				if (clash) throw new Error(`agent picks the model: drop ${clash}`);
				const { agent, ...rest } = params;
				const picked = resolveAgent(agent);
				return coldTool.execute(toolCallId, { ...rest, model: picked.model, role: params.role ?? picked.role, [AGENT_TYPE]: picked.name } as Static<typeof forkParams>, signal, onUpdate, ctx);
			}
			if ((process.env.PI_CONTEXT_CHILD && !isTeam()) || params.model === undefined || params.from !== undefined || params.mode !== undefined || params.branch !== undefined || params.base !== undefined) return forkTool.execute(toolCallId, params, signal, onUpdate, ctx);
			const model = resolveModel(params.model, undefined, ctx.modelRegistry.getAvailable());
			const role = withAgentSkills(ROLES[params.role ?? "reader"], agentOf(params));
			const hash = coldStubHash(stubRole(role), model, path.resolve(homeOf(ctx), expandHome(params.target ?? ".")), describeMain(pi, ctx, declaredRole(role)));
			const stub = `stub-${hash}`;
			const dir = path.join(stubsDir(), hash);
			const lock = `${dir}.lock`;
			const child = { name: forkName(registry, params.name, false, params.task), task: params.task };
			const common = { role: params.role, target: params.target, work: params.work, turns: params.turns, priority: params.priority };
			const source: Run = { id: hash, name: stub, role: role.name, state: "done", task: "", model, files: dir, cwd: homeOf(ctx), startedAt: 0 };
			const startChild = (task: ForkTask) => forkTool.execute(toolCallId, { ...common, ...task, [STUB_SOURCE]: source, [AGENT_TYPE]: agentOf(params) } as Static<typeof forkParams>, signal, onUpdate, ctx);
			const labelled = (text: string, verb = text.startsWith("queued ") ? "queued" : "started") => ({ content: [{ type: "text" as const, text: text.replace(/^[^\n]*/, (line) => `${verb} ${coldLabel(child.name, params.model!, model)} (background)${verb === "queued" ? (line.split("(background)")[1] ?? "") : ""}`) }], details: { name: child.name } });
			sweepFinished();
			if (warmMark(dir)) return labelled(textOf(await startChild(child)));
			const token = lockStub(lock);
			if (!token && (params.priority === "urgent" || (stubQueued(lock) && !slotsOf(role).full(role.name === "team", params.priority)))) return forkTool.execute(toolCallId, params, signal, onUpdate, ctx);
			if (token) {
				if (warmMark(dir, true)) {
					unlockStub(lock, token);
					return labelled(textOf(await startChild(child)));
				}
				let runId: string | undefined;
				publishFirstWorker(registry, () => runId, dir, lock, token, (error) => report(ctx, error));
				try {
					const result = await forkTool.execute(toolCallId, { ...params, name: child.name, [AGENT_TYPE]: agentOf(params) } as Static<typeof forkParams>, signal, onUpdate, ctx);
					runId = (result.details as { runId: string }).runId;
					return labelled(textOf(result));
				} catch (error) {
					unlockStub(lock, token);
					throw error;
				}
			}
			background.waitFor(child.name);
			detach(() => waiters.wait({ ...child, role: role.name, agent: agentOf(params), model, work: params.work, waitsFor: stub, startedAt: Date.now() }, { ...params, name: child.name }, () => awaitStub(dir, lock).then((ready) => (!background.isWaiting(child.name) ? undefined : ready ? startChild(child) : Promise.reject(new Error(`stub ${stub} was not published: its build ended without publishing`)))), (error) => (background.takeWaiting(child.name), failTask(ctx, params.role, child, error))))();
			return labelled(`\n${child.name} starts when ${stub} is published`, "waiting");
		},
	};
	pi.registerTool(coldTool);
	/** Restarts a lost run on its own session and worktree. */
	async function resumeRun(ctx: ExtensionToolContext, run: Run & { files: string }, callId: string, reloaded = false, turns?: number, priority?: Priority) {
		const role = withAgentSkills(ROLES[run.role as keyof typeof ROLES], run.agent); assertMayStart(role);
		const live = role.writes ? undefined : liveDir(registry.all(), run, homeOf(ctx)), moved = live?.note ?? "";
		if (live?.fellBack) run = { ...run, target: live.dir };
		const tree = await resumeTree(registry, run, role.writes, path.resolve(homeOf(ctx), expandHome(run.target ?? run.cwd ?? ".")), worktreesRoot());
		const provided = tree ? undefined : await providerWorkspace(registry, run, role.writes, path.resolve(homeOf(ctx), expandHome(run.target ?? run.cwd ?? ".")));
		const workspace = provided?.path;
		const { queued } = run, fresh = restartsCold(run);
		registry.update(run.id, { state: "running", firstStartedAt: run.firstStartedAt ?? run.startedAt, eta: startEta({ ...run, role: role.name }, run.work ? sessionWork(ctx).find((row) => row.key === run.work)?.type : undefined, installedValue("branchTypes"), readTable(), run.task), startedAt: Date.now(), endedAt: undefined, endedBy: undefined, queued: undefined, ...(!queued && { queuedAt: undefined }), ...(turns && { turnLimit: budgetTurns(registry, run.id, turns) }), ...(priority && { priority }) });
		const message = (queued ? "" : moved) + (queued?.message ?? (fresh ? `${worktreeLine(tree, role.writes ? (workspace ?? run.target ?? homeOf(ctx)) : undefined, run.task, role.name === "team")}Task: ${withNamedRefs(branchOf(ctx.sessionManager), run.task, [])}` : `${worktreeLine(tree, workspace)}Your session stopped before you finished. Continue the task from where you left off, and end by calling reply.`));
		const delegate = queued ? { entries: JSON.parse(readText(path.join(run.files, QUEUED_ENTRIES)) ?? "[]") as SessionEntry[], message, resume: queued.resume, summaryAt: queued.summaryAt, stagger: reloaded } : { message, resume: !fresh, stagger: reloaded };
		return startRun(ctx, { id: run.id, name: run.name, ref: `rc-fork-${run.name}-${callId}`, role, tree, workspace, createdWorkspace: provided?.created, target: run.target, model: queued?.model ?? run.model, files: run.files, reloaded, mode: queued?.mode ?? (fresh ? "cold" : "resume") }, delegate);
	}
	/** Gives a finished run a new task on its own session and model, in the background: on its own role, or as a writer in a new worktree when `upgrade` is set on a reader. */
	async function continueRun(ctx: ExtensionToolContext, name: string, task: string, toolCallId: string, upgradeRequested = false, work?: string, turns?: number, priority?: Priority, branch?: string) {
		sweepFinished(); registry.unarchive(name);
		const run = finishedRun(withMembers(registry.all()), name), upgrade = upgradeRequested && run.role !== "writer";
		if (upgrade && run.role !== "reader") throw new Error(`only a reader can become a writer: fork ${run.name} is a ${run.role}. A writer or team resumes with task and no role. Work in another checkout needs a new fork with target`);
		const context = run.context ?? 0;
		const cold = context > warmMax() || (context > idleResumeMax() && cacheLeftMs(run) === 0);
		const role = withAgentSkills(upgrade ? ROLES.writer : ROLES[run.role as keyof typeof ROLES], run.agent);
		assertMayStart(role);
		const live = role.writes ? undefined : liveDir(registry.all(), run, homeOf(ctx));
		registry.update(run.id, { state: "running", queuedAt: undefined, next: undefined, nextWork: undefined, nextTurns: undefined, nextPriority: undefined });
		const root = worktreesRoot();
		const dir = upgrade ? path.resolve(homeOf(ctx), run.target ?? run.cwd ?? ".") : undefined;
		let home: string | undefined, workspace: string | undefined, created = false;
		const tree = await (async () => {
			await background.ended(run.id);
			if (!dir) {
				const provided = run.tree ? undefined : await providerWorkspace(undefined, run, role.writes, path.resolve(homeOf(ctx), expandHome(run.target ?? run.cwd ?? ".")));
				({ path: workspace, created } = provided ?? { path: undefined, created: false });
				return run.tree && (await continueTree(run.tree, root, run.name, branch));
			}
			const checkout = await checkoutOf(dir, true);
			home = checkout ?? dir;
			if (isTeam()) assertInside(homeOf(ctx), home);
			if (!checkout) ({ path: workspace, created } = (await providerWorkspace(undefined, run, true, dir)) ?? { path: undefined, created: false });
			return checkout ? await createWorktree(checkout, root, run.name, branch ? { branch } : run.own) : undefined;
		})().catch((error: unknown) => {
			registry.update(run.id, { state: run.state, next: run.next, nextWork: run.nextWork, nextTurns: run.nextTurns, nextPriority: run.nextPriority });
			throw error;
		});
		registry.update(run.id, { state: "running", firstStartedAt: run.firstStartedAt ?? run.startedAt, eta: startEta({ ...run, role: role.name, agent: upgrade ? undefined : run.agent }, work ? sessionWork(ctx).find((row) => row.key === work)?.type : undefined, installedValue("branchTypes"), readTable(), task), role: role.name, ...(upgrade && { agent: undefined }), task, work: work ?? background.capacity?.resumedAsk?.({ name: run.name, task }, run) ?? run.work, turnLimit: startTurns(role.name, turns), priority, turnsUsed: undefined, tree, worktree: tree?.path ?? workspace ?? run.worktree, branch: tree?.branch, ...(home && { target: sameDir(home, ctx.cwd) ? undefined : home }), startedAt: Date.now(), endedAt: undefined, endedBy: undefined, outcome: undefined, notify: undefined });
		const rewind = context > resumeRewind() ? `Your context is ~${thousands(context)} tokens. Before this task, checkpoint rewind the finished work of earlier tasks into a summary.\n` : "";
		const head = `${upgrade ? "You are now a writer, so you may edit, commit and make the writes your task needs.\n" : ""}${worktreeLine(tree, workspace ?? home, task, role.name === "team")}`;
		const message = `${live?.note ?? ""}${head}${cold ? "" : rewind}Task: ${withNamedRefs(branchOf(ctx.sessionManager), task)}`;
		startRun(ctx, { id: run.id, name: run.name, ref: `rc-fork-${run.name}-${toolCallId}`, role, tree, workspace, createdWorkspace: created, target: live?.fellBack ? live.dir : run.target ?? run.cwd, model: cold ? (run.model ?? (ctx.model && `${ctx.model.provider}/${ctx.model.id}:${pi.getThinkingLevel()}`)) : run.model, files: run.files, mode: cold ? "cold" : "resume" }, { message, resume: !cold, summaryAt: cold ? (live?.note ?? "").length + head.length : undefined, stagger: cacheLeftMs(run) === 0 });
		return { content: [{ type: "text" as const, text: `continued fork ${run.name}${cold ? ` cold with a summary: ${context <= warmMax() ? `its cache expired and it holds ~${thousands(context)} tokens, over ${thousands(idleResumeMax())}` : `it holds ~${thousands(context)} tokens, over ${thousands(warmMax())}`}` : ""} (background)${upgrade ? " as a writer" : ""}` }], details: { name: run.name, runId: run.id } };
	}
	registerStaffed(pi, registry, cancelTool(registry, background, (name) => waiters.drop(name)));
	registerStaffed(pi, registry, {
		name: "fork_resume",
		label: "Fork resume",
		description:
			`Without task, restart a background fork that a reload, a crash, the end of the session or fork_cancel stopped, on its own session and worktree. With task, give a finished fork (done, found-it, blocked, failed or cancelled), warm or cold, a new task on its own session, model and role, or cold on a summary of that session when it holds over ${warmMax()} tokens, or over ${idleResumeMax()} once its prompt cache expired: a reader works in its old directory, a writer in a new worktree from the current branch of its checkout, or its kept one. With task and role writer, a finished reader continues as a writer in a new worktree from the current branch of its checkout. Both run in the background. Only a finished reader takes role. A writer or team resumes with task and no role. With task on a fork that is still running, queue one task, which the fork starts after it replies done or found-it. fork_cancel drops the queued task.`,
		promptSnippet: "Resume a lost background fork, give a finished fork a new task, or queue a task for a running fork",
		promptGuidelines: [
			"Use fork_resume with task instead of fork when a finished fork of the same role and directory already holds the context the task needs, and its prompt cache is still warm: the fork tool's result names such a fork.",
		],
		parameters: Type.Object({
			name: Type.String({ description: "Name of the lost, finished or running fork" }),
			task: Type.Optional(Type.String({ description: "A new task for a finished fork, or one a running fork starts after it replies. Without it, a lost fork continues its own task" })),
			role: Type.Optional(Type.Literal("writer", { description: "Only a finished reader takes role. With task: upgrade a finished reader to a writer on its own session, for a task that needs writes its role blocked" })),
			branch: Type.Optional(Type.String({ description: "With task, for a writer or an upgrade to writer: an existing branch, such as an open PR's, for its worktree to move to. A team writer pushes only the branch its worktree holds. The branch its worktree already holds continues in place. A writer with unlanded work in its worktree refuses" })),
			work: Type.Optional(Type.String({ description: "With task: the key of the work ask the new task staffs, as for fork. Without it, the fork staffs the one ask the new task names, else its earlier ask" })), turns: TURNS_PARAM, priority: PRIORITY_PARAM,
		}),
		async execute(toolCallId, params, _signal, _onUpdate, ctx) {
			recordMainTools(ctx, toolCallId);
			assertNotPaused();
			assertMayFork(ctx, params.work);
			if ((params.role !== undefined || params.branch !== undefined) && params.task === undefined) throw new Error("role writer and branch need a task");
			const running = params.task !== undefined && registry.live().find((live) => !live.stub && live.name === params.name);
			if (running && params.role !== undefined) throw new Error(`only a reader that has finished can become a writer: fork ${running.name} is running. Omit role to queue the task for after it replies, or use fork_steer to change its current task`);
			if (running && params.task !== undefined) {
				if (running.next !== undefined) throw new Error(`a task is already queued for fork ${running.name}: ${running.next}. Run fork_cancel on the queued task first, or start a cold reviewer for a different task with fork and agent or model`);
				registry.update(running.id, { next: params.task, nextWork: params.work, nextTurns: params.turns, nextPriority: params.priority });
				return { content: [{ type: "text", text: `queued for fork ${running.name} (background): ${params.task} starts after it replies, at ${params.priority ?? "normal"} priority` }], details: { name: running.name, runId: running.id, queued: true } };
			}
			if (params.task !== undefined) return continueRun(ctx, params.name, params.task, toolCallId, params.role === "writer", params.work, params.turns, params.priority, params.branch);
			registry.unarchive(params.name);
			const retry = takeRetry(params.name);
			if (retry) return coldTool.execute(toolCallId, retry as Static<typeof forkParams>, _signal, _onUpdate, ctx);
			const lost = registry.all().filter(canResume);
			const cancelled = registry.withArchived().filter(continuesCancelled);
			const earlier = () => (background.sessionFile ? savedRunsBefore(background.sessionFile) : []).filter((candidate) => candidate.name === params.name && (canResume(candidate) || continuesCancelled(candidate))).at(-1);
			const run = lost.filter((candidate) => candidate.name === params.name).at(-1) ?? cancelled.filter((candidate) => candidate.name === params.name).at(-1) ?? (registry.withArchived().some((candidate) => candidate.name === params.name) ? undefined : earlier());
			const elsewhere = run ? undefined : registry.all().filter((candidate) => candidate.name === params.name && candidate.state === "lost" && runsElsewhere(candidate)).at(-1);
			if (elsewhere) throw new Error(`fork ${params.name} is running in pid ${elsewhere.pid}, so resuming it here would start a second copy`);
			const ended = run ? undefined : registry.all().filter((candidate) => !candidate.stub && candidate.name === params.name && !isLive(candidate) && candidate.state !== "lost").at(-1);
			assertStarted(ended);
			if (ended) throw new Error(`fork ${params.name} is ${ended.state}, not lost, so it has nothing to continue. Run fork_resume with a task to run it again. A fork cancelled before it started has no session, so restate its original task in that task`);
			if (!run?.files) throw new Error(`no lost fork ${params.name} to resume. Resumable: ${[...new Set([...lost, ...cancelled].map((candidate) => candidate.name))].join(", ") || "none"}${workKeyHint(registry.all(), params.name)}`);
			const cause = await resumeRun(ctx, { ...run, files: run.files }, toolCallId, false, params.turns, params.priority);
			if (cause) throw new Error(`fork ${run.name} did not resume: ${cause}`);
			return { content: [{ type: "text", text: `resumed fork ${run.name} (background)` }], details: { name: run.name, runId: run.id } };
		},
	});
	registerStaffed(pi, registry, steerTool(registry, steerFork));
	/** Steers the live fork `name`, or continues it with `message` as its new task when it finished. `refs` names the lead's refs in a live fork's message. */
	async function steerFork(ctx: ExtensionToolContext, name: string, message: string, callId: string, refs: boolean, turns?: number, priority?: Priority) {
		const target = (registry.unarchive(name), steerTarget(registry, name));
		if (target && !isLive(target)) return continueRun(ctx, name, message, callId, false, undefined, turns, priority);
		const inTeam = target ? undefined : liveMember(registry.all(), name);
		if (inTeam) return steerFork(ctx, inTeam.team.name, `[for member ${name}] ${message}`, callId, refs, turns, priority);
		const held = await background.steer(name, target && refs ? withNamedRefs(branchOf(ctx.sessionManager), message) : message, { turns, priority }).catch((error: Error) => { throw withWorkKeyHint(error, target ? [] : registry.all(), name); });
		return { content: [{ type: "text" as const, text: held ?? `steered fork ${name}. Run fork_list with name ${name} to see whether it received the message.` }], details: { name } };
	}
	let waitersHeld = false, latestCtx: ExtensionContext | undefined;
	const restored: [id: string, reason: string][] = [], waiters = stubWaiters(pi, () => background.closing, registry);
	pi.on("session_shutdown", () => (recordMainTools(undefined), waiters.save()));
	pi.on("session_start", (event, ctx) => {
		if (process.env.PI_CONTEXT_CHILD && !isTeam()) return;
		const reason = startReason(event.reason, ctx.sessionManager.getSessionFile?.());
		restored.push(...registry.takeRestored().map((id): [string, string] => [id, reason]));
		waiters.restore(reason, ctx.sessionManager);
		waitersHeld = reason === "held";
	});
	const resumeRestored = async (ctx: ExtensionContext, fromUser = false) => {
		const [resumed, failed]: string[][] = [[], []];
		for (const entry of restored.splice(0)) {
			const [id, reason] = entry;
			if (reason === "held" && !fromUser) { restored.push(entry); continue; }
			const run = registry.get(id);
			if (!run || !autoResumes(run, reason)) continue;
			if (!run.queued) registry.update(run.id, { autoResumes: (run.autoResumes ?? 0) + 1 });
			await resumeRun(ctx as ExtensionToolContext, { ...run, files: run.files! }, `reload-${run.id}`, true).then(() => resumed.push(run.name), (error) => failed.push(`${run.name} (${errorMessage(error)})`));
		}
		for (const { name, params } of waitersHeld && !fromUser ? [] : waiters.take()) await coldTool.execute(`reload-${name}`, params as Static<typeof forkParams>, undefined, undefined, ctx as ExtensionToolContext).then(() => resumed.push(name), (error) => failed.push(`${name} (${errorMessage(error)})`));
		const lines = [failed.length ? `could not resume lost forks: ${failed.join(", ")}. fork_resume continues each.` : "", resumed.length ? `resumed forks: ${resumed.join(", ")}` : ""].filter(Boolean);
		return lines.length ? { customType: RESULTS_TYPE, content: lines.join("\n"), display: true } : undefined;
	};
	pi.on("before_agent_start", async (_event, ctx) => resumeRestored(ctx, true).then((message) => message && { message }));
	setFlagResumer(async (resume) => { if (latestCtx) await steerOutside(latestCtx, resume.fork, resume.task); });
	pi.on("turn_start", async (_event, ctx) => {
		latestCtx = ctx;
		void (await resumeRestored(ctx).then((message) => message && sendOrHold(pi, message, { deliverAs: "steer" })));
	});
	/** Steers or continues fork `name` from outside a tool call, as the user's fork view does, and returns the outcome line. */
	const steerOutside = async (ctx: ExtensionContext, name: string, message: string) => (await steerFork(ctx as ExtensionToolContext, name, message, `view-${newRunId()}`, false)).content[0].text;
	return { steer: steerOutside };
}
export { assertMayFork, copySession, rehomeSession, steerTarget, worktreesRoot } from "./forks/session.ts";
export { briefReason, worktreeLine } from "./forks/report.ts";
export { KEEP_FINISHED_MS, sweepFinished } from "./forks/stub.ts";
/** The agent a writer fork with no agent, model, from or mode runs as: a cold worker on the sonnet alias. */
const DEFAULT_WRITER_AGENT = "worker@sonnet";
export { coldLabel, maxLive, maxReaders, maxWork, summarizeSession, type Summarize } from "./forks/settings.ts";
export { NAMED_REF_MAX_CHARS, resolveModel, seedEntries, withNamedRefs } from "./forks/seed.ts";
export { startCosts } from "./forks/price.ts";
