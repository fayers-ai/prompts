import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { type ExtensionAPI, type ExtensionToolContext, getAgentDir, type SessionEntry } from "@earendil-works/pi-coding-agent";
import { withThreadCaps } from "../cap.ts";
import { sharedSlotsDir } from "./slots.ts";
import { type BridgeConfig, type BridgeOptions, describeMain, forwardedBridge, readBridgeConfig, serveBridge, writeLeadPrefix } from "../bridge.ts";
import { COLD_CARD, declaredRole, readHandshake, readOnlyMcp, type Role, withReadMcp, WRITER_RULES } from "../roles.ts";
import { cacheRetentionOf, type ForkMode, forkRegistry, MEMBERS_FILE, registryOf, type Run, sessionFileOf } from "../registry.ts";
import { installedSetting } from "../installed.ts";
import { RpcChild, type Turn, type Usage } from "../runner.ts";
import { stateDir } from "../state/dir.ts";
import { fileOf } from "../work/store.ts";
import { coldKey, resumeKey, warmUp } from "./cache/warmup.ts";
import { coldArgs } from "./cold/skills.ts";
import { FINISHED_MARK, forkSettings, SUMMARY_USAGE_FILE } from "./settings.ts";
import { jsonl, keepSession, permissionParent, relayDialog, stubRole } from "./stub.ts";
import { rehomeSession } from "./session.ts";
import { firstMissNote, readText } from "./report.ts";
import { detach } from "../../core/detached.js";
import { deltaLine, FORK_TURN_EVENT } from "../../core/watcher/index.js";

/** The cost of the summary call that started this fork, or undefined when it had none. */
function summaryCost(files: string): number | undefined {
	try { const total = (JSON.parse(fs.readFileSync(path.join(files, SUMMARY_USAGE_FILE), "utf8")) as { cost?: { total?: unknown } }).cost?.total; return typeof total === "number" ? total : undefined; } catch { return undefined; }
}

/** The ask file and key a fork staffs, which its `work` tool changes. Empty where it staffs none. */
const workEnv = (ctx: ExtensionToolContext, runId: string) => {
	const key = forkRegistry()?.get(runId)?.work;
	return key ? { PI_CONTEXT_WORK_FILE: fileOf(ctx.cwd, ctx.sessionManager.getSessionId()), PI_CONTEXT_WORK_KEY: key } : { PI_CONTEXT_WORK_FILE: "", PI_CONTEXT_WORK_KEY: "" };
};

export const newRunId = () => randomUUID().slice(0, 8);

export type DelegateOptions = {
	role: Role;
	/** How the delegate starts. */
	mode: ForkMode;
	name: string;
	entries?: readonly SessionEntry[];
	message: string;
	signal?: AbortSignal;
	command?: string[];
	/** Names the run in the delegate's environment (PI_CONTEXT_RUN_ID). */
	runId?: string;
	/** Runs the delegate as a cold worker on this model: an empty session, and only the role's skills and MCP tools. */
	model?: string;
	/** Runs the delegate's MCP calls in main, so the delegate starts no MCP servers of its own. */
	mcp?: BridgeOptions["execute"];
	/** Main's bridge, which a team passes to its member in place of serving one. */
	forward?: BridgeConfig;
	/** The worktree a writer works in. */
	worktree?: string;
	/** The main checkout the writer's worktree belongs to. */
	repo?: string;
	/** The directory the delegate works in instead of main's. */
	cwd?: string;
	/** The run's file directory. A new one is made when it is not given. */
	files?: string;
	/** Continue the session already in `files` instead of seeding a new one. */
	resume?: boolean;
	/** With `resume`: wait for another fork resuming on the same prompt prefix to end its first request, as the prefix's cache expired. */
	stagger?: boolean;
	/** Starts without naming the role: a stub that cold workers of every role copy. */
	stub?: boolean;
	/** Keeps the run's files when the delegate ends, so a lost run can resume. */
	keep?: () => boolean;
	/** Keeps the run's files for `sweepFinished` to remove after `KEEP_FINISHED_MS`, so the finished run can continue. */
	continuable?: boolean;
	/** Receives the child once it has started. */
	onChild?: (child: RpcChild) => void;
	/** Runs while a cold worker waits for another to write the prompt cache it shares, and with false once it stops waiting. */
	onWarmup?: (waiting: boolean) => void;
	/** Runs after the first turn while the session is still open; `resume` prompts it again. */
	onTurn?: (turn: Turn) => Promise<void>;
};

/** Runs the role's session on a copy of the given entries with main's model, thinking level and directory, or as a cold worker with `model`, and returns its first turn. */
export async function runDelegate(pi: ExtensionAPI, ctx: ExtensionToolContext, { role, mode, name, entries = [], message, signal, command, runId = newRunId(), model, mcp, forward, worktree, repo, cwd, files = stateDir(undefined, randomUUID()), resume, stagger, stub, keep, continuable, onChild, onWarmup, onTurn }: DelegateOptions): Promise<Turn & Pick<Run, "lastRequestAt" | "context"> & { cacheMiss?: string }> {
	if (!ctx.model) throw new Error("Cannot start a delegate without a model.");
	const session = resume && model ? sessionFileOf(files, true) : undefined;
	if (resume && model && !session) throw new Error("The cold worker's session is gone.");
	const agentDir = getAgentDir();
	registryOf().update(runId, { files, model });
	const seed = path.join(files, "seed.jsonl");
	const handshake = path.join(files, "handshake.json");
	const cardFile = path.join(files, "card.md");
	const sessionDir = path.join(files, "session");
	const started = resume ? readHandshake(handshake) : undefined;
	const inherited = resume ? started?.inherited : model ? undefined : (entries.at(-1)?.id ?? null);
	const warm = { model: started?.model ?? `${ctx.model.provider}/${ctx.model.id}`, thinking: started?.thinking ?? pi.getThinkingLevel() };
	if (!model && inherited === undefined) throw new Error("Cannot resume a warm fork without its inherited boundary");
	let bridge: Awaited<ReturnType<typeof serveBridge>> | undefined;
	let child: RpcChild | undefined;
	let warmed: (() => void) | undefined;
	try {
		fs.mkdirSync(files, { recursive: true, mode: 0o700 });
		fs.rmSync(path.join(files, FINISHED_MARK), { force: true });
		const settings = forkSettings(pi, ctx);
		const { memoryMax, cpuQuota, totalCpuQuota, threads } = settings;
		const readMcp = [...settings.readMcp, ...readOnlyMcp(withReadMcp(role, settings.readMcp), pi.getAllTools())];
		const allowed = withReadMcp(role, readMcp);
		bridge = mcp && (await serveBridge({ role: allowed, execute: mcp }));
		const main = bridge && ((started?.role.name === role.name && readBridgeConfig(handshake)) || describeMain(pi, ctx, model ? (role.name === "team" ? allowed : declaredRole(role)) : undefined, readBridgeConfig(handshake)?.tools));
		const route = main && bridge ? { ...main, socket: bridge.socket } : forward && forwardedBridge(forward, role, readMcp, Boolean(model));
		fs.writeFileSync(handshake, JSON.stringify({ role: role.name, ...(stub && { stub }), worktree, repo, inherited, ...(!model && warm), ...(model && started && { billedFrom: started.billedFrom, cacheKey: started.cacheKey }), readMcp, bridge: route, section: started ? started.section : (main || describeMain(pi, ctx)).section }), { mode: 0o600 });
		if (model) fs.writeFileSync(cardFile, COLD_CARD, { mode: 0o600 });
		else if (!resume) {
			writeLeadPrefix(files);
			fs.writeFileSync(seed, jsonl([{ ...ctx.sessionManager.getHeader(), id: randomUUID(), ...(cwd && { cwd }), piContextFork: { parentSessionId: ctx.sessionManager.getHeader()?.id, inherited } }, ...entries]), { mode: 0o600 });
		}
		const childCwd = (model && worktree) || cwd || ctx.cwd;
		if (session) rehomeSession(session, childCwd);
		child = RpcChild.start({
			command,
			limits: { memoryMax, cpuQuota, totalCpuQuota },
			cwd: childCwd,
			args: model
				? coldArgs(role, { model, sessionDir, cardFile, skillsDir: path.join(agentDir, "skills"), session })
				: ["--mode", "rpc", "--session", seed, "--model", warm.model, "--thinking", warm.thinking, ...(route ? ["--no-mcp"] : [])],
			env: { ...withThreadCaps(process.env, threads), PI_CONTEXT_CHILD: handshake, PI_CONTEXT_GATED: "1", PI_CONTEXT_ROLE: role.name, PI_CONTEXT_RUN_ID: runId, PI_CONTEXT_FORK_MODE: mode, PI_CONTEXT_WORKTREE: worktree, PI_SUBAGENT_PARENT_SESSION: permissionParent(ctx), PI_CONTEXT_MEMBERS_FILE: role.name === "team" ? path.join(files, MEMBERS_FILE) : "", PI_CONTEXT_SLOTS_DIR: sharedSlotsDir(), PI_CACHE_RETENTION: cacheRetentionOf(role.name), ...workEnv(ctx, runId) },
			signal,
			onUi: relayDialog(name, ctx),
		});
		onChild?.(child);
		const last: Pick<Run, "lastRequestAt" | "context"> = {};
		let first: Usage | undefined;
		let waited = false;
		const turnLines: string[] = [];
		child.watch((record) => {
			const line = record.type === "message_end" && record.message && deltaLine(record.message, "lead");
			if (line) turnLines.push(line);
			if (record.type === "agent_settled" && turnLines.length) { const turn = turnLines.splice(0).join("\n"); detach(() => pi.events.emit(FORK_TURN_EVENT, { fork: name, turn }))(); }
			if (record.type !== "message_end" || record.message?.role !== "assistant") return;
			const { input = 0, output = 0, cacheRead = 0, cacheWrite = 0 } = record.message.usage ?? {};
			first ??= record.message.usage;
			Object.assign(last, { lastRequestAt: Date.now(), context: input + output + cacheRead + cacheWrite });
			warmed?.();
		});
		const prefix = resume ? stagger && resumeKey(files, Boolean(model)) : model && coldKey(model, stubRole(role).name, stubRole(role).skills, main ?? route);
		if (prefix) warmed = await warmUp(prefix, (waiting) => { waited ||= waiting; onWarmup?.(waiting); }, signal);
		const roleChanged = started !== undefined && !started.stub && started.role.name !== role.name;
		const announced = mode === "cold" || roleChanged;
		const roleChange = roleChanged ? `Your role is now ${role.name}. Earlier role instructions no longer apply.` : "";
		const coldWriter = model && role.name === "writer";
		const where = coldWriter && worktree ? `You work in your worktree ${worktree}, not in the directory your system prompt names.` : "";
		const intro = stub ? undefined : !model && !resume ? role.card : announced ? [roleChange, role.duty, where, coldWriter && readText(path.join(agentDir, WRITER_RULES))].filter(Boolean).join("\n\n") : undefined;
		const turn = await child.prompt(intro ? `${intro}\n\n${message}` : message);
		await onTurn?.(turn);
		return { ...turn, ...last, cacheMiss: firstMissNote(first, waited, installedSetting("cacheMissTokens")) };
	} finally {
		warmed?.();
		await child?.close();
		await bridge?.close();
		let retained = true;
		try { if (child) await keepSession(files, Boolean(model), name, runId, agentDir, { role: role.name, mode, model: model ?? warm.model, summary: mode === "cold" ? summaryCost(files) : undefined }); } catch (error) {
			retained = false;
			console.warn(`pi-context: could not retain session in ${files}; keeping the full run for recovery: ${String(error)}`);
		}
		const kept = keep?.();
		if (retained && !kept && continuable && child) fs.writeFileSync(path.join(files, FINISHED_MARK), "");
		else if (retained && !kept) fs.rmSync(files, { recursive: true, force: true });
	}
}

