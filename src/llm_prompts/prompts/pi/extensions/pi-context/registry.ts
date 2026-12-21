// Keeps the state of every fork run, shared by the extensions of one pi process.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import type { ExtensionToolContext, SessionEntry } from "@earendil-works/pi-coding-agent";
import path from "node:path";
import { cacheLifetimeMs } from "../context-fold.ts";
import type { Pool } from "./background.ts";
import type { RunEta } from "./eta/key.ts";
import type { Priority } from "./forks/slots.ts";

/** How a delegate starts: on a copy of main's session, as a cold worker, on a copy of a finished fork's session, or on its own session again. */
export type ForkMode = "warm" | "cold" | "from" | "resume";

export type RunState = "running" | "landing" | "done" | "found-it" | "blocked" | "failed" | "lost" | "cancelled";

/** The kind a view shows for a run: its agent type, else its role. */
export const kindOf = (run: Run): string => run.agent ?? run.role;

export type Run = {
	id: string;
	name: string;
	role: string;
	/** The `agent` type a cold worker runs as, such as reasoner. A reader that becomes a writer drops it. */
	agent?: string;
	state: RunState;
	task: string;
	/** The key of the work ask the run staffs. */
	work?: string;
	/** The task ETA key the run resolved at its start, and the estimate it showed. */
	eta?: RunEta;
	outcome?: string;
	/** The first line of the run's last reply. */
	replyLine?: string;
	notify?: boolean;
	ref?: string;
	/** The `ref` the run's reply names, such as its PR URL. */
	replyRef?: string;
	worktree?: string;
	branch?: string;
	/** A writer's worktree, as the landing needs it. */
	tree?: { repo: string; path: string; branch: string; base: string; snapshot: string; own?: boolean; start?: string };
	/** The git checkout the delegate works in, when it is not the session's directory. */
	target?: string;
	/** The session's directory when the run started. */
	cwd?: string;
	/** The run id of the team that started it, absent for a run main started. */
	owner?: string;
	/** The branch and base a writer fork asked for, kept so a resume that has to create its worktree again uses them. */
	own?: { branch?: string; base?: string };
	/** The directory of the delegate's seed, handshake and session files. */
	files?: string;
	/** The name of the fork that began the prompt cache group it joined by starting from a finished fork's session. */
	from?: string;
	/** The prompt cache key its requests send when it joined such a group. */
	cacheKey?: string;
	/** An automatic cold stub, which no `from`, `fork_resume` or `fork_steer` can continue, with the pool of the cold worker it is built for, whose slot it takes. */
	stub?: Pool | true;
	/** The PI_CACHE_RETENTION the delegate runs with, which sets its prompt cache's lifetime. */
	cacheRetention?: string;
	/** The model of a cold worker. */
	model?: string;
	startedAt: number;
	/** When the run first started, kept across `fork_resume`: the start of the usage billed to it. */
	firstStartedAt?: number;
	endedAt?: number;
	/** When the delegate's last model request ended, which starts its prompt cache's lifetime. */
	lastRequestAt?: number;
	/** The context size of the delegate's last request, in tokens. */
	context?: number;
	/** A team member's last tool call or reply line, which its team writes for the lead's widget. */
	last?: string;
	/** What a fork waiting for a free slot starts with, so `fork_resume` can start it after a reload. */
	queued?: { message: string; resume: boolean; summaryAt?: number; mode?: ForkMode; model?: string };
	/** When the fork last began waiting for a free slot, kept after it starts. */
	queuedAt?: number;
	/** The task `fork_resume` queued while the fork was running, which it starts after it replies. */
	next?: string;
	/** The work ask key of that queued task. */
	nextWork?: string;
	/** The turn budget of that queued task. */
	nextTurns?: number;
	/** The priority of that queued task. */
	nextPriority?: Priority;
	/** How soon the fork gets a slot, normal when unset. */
	priority?: Priority;
	/** The turn count of its current task at which the fork is told to stop and reply. */
	turnLimit?: number;
	/** The assistant turns its children took on the current task, kept across restarts. */
	turnsUsed?: number;
	/** The PR numbers a writer's replies named. */
	prs?: string[];
	/** The digest lines of its results that main has not read yet, one per line. */
	unread?: string;
	/** Why the session that ran it ended while it was live. */
	endedBy?: string;
	/** How many times a new session resumed it by itself since its child last replied. */
	autoResumes?: number;
	/** Steering messages sent before its child started, which the child gets once it does. */
	held?: string[];
	/** The pid of the pi process that last ran it. */
	pid?: number;
	/** The start time of that process, which tells it from a later process given the same pid. */
	pidStart?: number;
};

const LIVE: RunState[] = ["running", "landing"];

/** Whether the session started the run: a team its own members, main its own forks. */
export const isOwnRun = (run: Run): boolean => run.owner === process.env.PI_CONTEXT_RUN_ID;

export const isLive = (run: Run): boolean => LIVE.includes(run.state);

export const FINISHED: RunState[] = ["done", "found-it", "blocked", "failed"];

/** The PI_CACHE_RETENTION a delegate of `role` runs with: main's for a team, short for every other role. */
export const cacheRetentionOf = (role: string): string | undefined => (role === "team" ? process.env.PI_CACHE_RETENTION : "short");

/** The milliseconds a finished run's prompt cache has left, 0 once expired, or undefined without a recorded request. */
export const cacheLeftMs = (run: Run, now = Date.now()): number | undefined => {
	const deadline = cacheDeadline(run);
	return deadline === undefined ? undefined : Math.max(0, deadline - now);
};

/** When a run's prompt cache expires, or undefined without a recorded request. */
export const cacheDeadline = (run: Run): number | undefined => (run.lastRequestAt === undefined ? undefined : run.lastRequestAt + cacheLifetimeMs(run.cacheRetention ?? cacheRetentionOf(run.role)));

/** When the cache a fork in `mode` starts from expires, so it must leave the slot queue by then: main's cache from when it was queued for a warm fork, its source's for a from-fork, its own for a resume. Cold forks, stub builds and teams start from no cache, and a cache that already expired gives no deadline. */
export const slotDeadline = (run: Run | undefined, mode: ForkMode, runs: Run[], now = Date.now()): number | undefined => {
	if (!run || run.stub || run.role === "team") return undefined;
	const source = runs.filter((candidate) => candidate.name === run.from && candidate.id !== run.id).at(-1);
	const deadline = mode === "warm" ? (run.queuedAt ?? now) + cacheLifetimeMs() : mode === "from" ? source && cacheDeadline(source) : mode === "resume" ? cacheDeadline(run) : undefined;
	return deadline !== undefined && deadline > now ? deadline : undefined;
};

/** A token count in thousands, such as 120K. */
export const thousands = (count: number) => `${Math.round(count / 1000)}K`;

export const cacheText = (left: number): string => (left > 0 ? `cache ${Math.ceil(left / 60_000)}m` : "cache expired");

/** The session file a run's delegate wrote: the seed of a warm fork, or the newest session of a cold worker. */
export function sessionFileOf(files: string, cold: boolean): string | undefined {
	if (!cold) return fs.existsSync(path.join(files, "seed.jsonl")) ? path.join(files, "seed.jsonl") : undefined;
	return coldSessionFilesOf(files).at(-1);
}

/** Every session a cold worker's run wrote, oldest first: one per cold start or cold resume. */
export function coldSessionFilesOf(files: string): string[] {
	const sessions = path.join(files, "session");
	if (!fs.existsSync(sessions)) return [];
	const found = fs.readdirSync(sessions, { recursive: true, encoding: "utf8" }).filter((file) => file.endsWith(".jsonl")).map((file) => path.join(sessions, file));
	return found.sort((a, b) => fs.statSync(a).mtimeMs - fs.statSync(b).mtimeMs);
}

/** How many times in a row a new session resumes a lost run by itself before it reports the run lost instead. */
export const AUTO_RESUME_LIMIT = 3;

/** The session starts, as `startReason` names them, that continue the session a lost run belongs to: a reload, a restart, or a manual start or resume that holds the run until the user's first message. */
export const CONTINUING_STARTS = ["reload", "restart", "held"];

/** Whether a session starting for `reason` resumes the lost run by itself. */
export const autoResumes = (run: Run, reason: string): boolean => CONTINUING_STARTS.includes(reason) && isOwnRun(run) && canResume(run) && (run.autoResumes ?? 0) < AUTO_RESUME_LIMIT;

/** The start time of process `pid` in epoch ms from ps, for a platform without /proc such as macOS, or undefined where ps has none. */
export const psStart = (pid: number): number | undefined => {
	const { stdout } = spawnSync("ps", ["-o", "lstart=", "-p", String(pid)], { encoding: "utf8", env: { ...process.env, LC_ALL: "C" } });
	const ms = Date.parse(stdout?.trim() ?? "");
	return ms > 0 ? ms : undefined;
};

/** The start time of process `pid` in clock ticks from /proc, else from ps, or undefined where neither has one. */
export const processStart = (pid: number): number | undefined => {
	try {
		const tick = Number(fs.readFileSync(`/proc/${pid}/stat`, "utf8").split(")").pop()?.trim().split(/\s+/)[19]);
		return tick > 0 ? tick : undefined;
	} catch {
		return fs.existsSync("/proc/self") ? undefined : psStart(pid);
	}
};

let ownStart: number | undefined;

/** This process's pid and start time, which a run records as the process that runs it. */
const ownProcess = () => ({ pid: process.pid, pidStart: (ownStart ??= processStart(process.pid)) });

/** Whether a process with this pid runs, counting one this user may not signal. */
export const pidAlive = (pid: number) => {
	if (pid <= 0) return false;
	try {
		process.kill(pid, 0);
		return true;
	} catch (error) {
		return (error as NodeJS.ErrnoException).code === "EPERM";
	}
};

/** Whether another pi process that still runs started the run, such as a second pi on the same session file. */
export const runsElsewhere = ({ pid, pidStart }: Run): boolean => {
	if (!pid || pid === process.pid || !pidAlive(pid)) return false;
	const started = pidStart && processStart(pid);
	return !started || started === pidStart;
};

/** Whether a lost cold worker ended before it wrote its session, so it restarts cold from its task. */
export const restartsCold = (run: Run): boolean => run.state === "lost" && !run.queued && Boolean(run.model && run.task && run.files && !sessionFileOf(run.files, true));

/** Whether a lost run that no other live pi process runs has its session still there to continue, never started, or restarts cold from its task. */
export const canResume = (run: Run): boolean => !run.stub && run.state === "lost" && !runsElsewhere(run) && Boolean(run.queued || (run.files && sessionFileOf(run.files, Boolean(run.model))) || restartsCold(run));
/** Whether a cancelled run still has its session, so `fork_resume` without a task continues it. */
export const continuesCancelled = (run: Run): boolean => !run.stub && run.state === "cancelled" && Boolean(run.files && sessionFileOf(run.files, Boolean(run.model)));

const MAIN_TOOLS = Symbol.for("llm-prompts.pi-context.main-tools");
type ToolContext = ExtensionToolContext;
/** A tool context of main and the id of the tool call it belongs to. */
export type MainTools = { ctx: ToolContext; callId: string };
const mainTools = (): { current?: MainTools; waiters: Set<(found: MainTools) => void> } => ((globalThis as any)[MAIN_TOOLS] ??= { waiters: new Set() });

/** How long a fork's MCP call waits for main to run its first tool after a reload. */
export const MAIN_TOOLS_WAIT = { ms: 60_000 };

/** Records the newest tool context of main and its tool call id, which run the MCP calls of the forks. Call it first in the execute of every tool main registers. */
export function recordMainTools(ctx: ToolContext | undefined, callId = ""): void {
	const holder = mainTools();
	holder.current = ctx && { ctx, callId };
	if (holder.current) for (const resolve of holder.waiters) resolve(holder.current);
}

/** The note that wakes main to run a tool, so a fork's MCP call that waits for main's tool context can run. */
export const MAIN_TOOLS_WAKE = "A fork's MCP call waits for main to run a tool after the reload. Run fork_list once.";

/** The newest tool context of main, or the next one within `MAIN_TOOLS_WAIT.ms`. Without one, `wake` runs for the first call that waits. */
export function mainToolsContext(wake?: () => void): Promise<MainTools | undefined> {
	const { current, waiters } = mainTools();
	if (current) return Promise.resolve(current);
	if (!waiters.size) wake?.();
	return new Promise((resolve) => {
		const timer = setTimeout(() => (waiters.delete(done), resolve(undefined)), MAIN_TOOLS_WAIT.ms);
		const done = (found: MainTools) => (clearTimeout(timer), waiters.delete(done), resolve(found));
		waiters.add(done);
	});
}

/** The file in a team's run dir where the team writes its members' state, for its lead's widget. */
export const MEMBERS_FILE = "members.json";

/** The state of the members of the team whose run dir is `files`, as the team last wrote it, or none. */
export const membersOf = (files: string): Run[] => {
	try {
		return JSON.parse(fs.readFileSync(path.join(files, MEMBERS_FILE), "utf8")) as Run[];
	} catch {
		return [];
	}
};

/** A cold worker that waits on the build of `stub` before it starts. */
export type StubWaiter = Pick<Run, "name" | "role" | "agent" | "model" | "task" | "work" | "startedAt" | "endedAt"> & { waitsFor: string };

const WAITER_ID = "waiting:";

/** A cold worker waiting on its stub, shown as a queued running run with an id of its own. */
export const queuedRun = (waiter: StubWaiter): Run => ({ ...waiter, id: `${WAITER_ID}${waiter.name}`, state: "running", queued: { message: "", resume: false } });

/** Whether `run` is a `queuedRun`, which the stub waiters save and restore on their own. */
export const isWaiter = (run: Run): boolean => run.id.startsWith(WAITER_ID);

export class Registry {
	private runs = new Map<string, Run>();
	/** The cold workers waiting on a stub build, by name. */
	readonly stubWaiters = new Map<string, StubWaiter>();
	/** The restored runs `restore` did not keep, which `unarchive` brings back. */
	private archived = new Map<string, Run>();
	private restored: string[] = [];
	private listeners = new Set<(run: Run) => void>();

	/** `membersFile` is where every change writes the runs, for the process that started this one. */
	private membersFile: string | undefined;

	/** The live progress the members file adds to each run, which the team's widget tracks. */
	progress: ((id: string) => Partial<Run>) | undefined;

	constructor(membersFile = process.env.PI_CONTEXT_MEMBERS_FILE) {
		this.membersFile = membersFile;
	}

	start(run: Run): Run {
		if (process.env.PI_CONTEXT_RUN_ID) run.owner = process.env.PI_CONTEXT_RUN_ID;
		Object.assign(run, ownProcess());
		this.runs.set(run.id, run);
		this.notify(run);
		return run;
	}

	update(id: string, patch: Partial<Run>): Run | undefined {
		const run = this.runs.get(id);
		if (!run) return undefined;
		Object.assign(run, patch, patch.state === "running" && ownProcess());
		this.notify(run);
		return run;
	}

	get(id: string): Run | undefined {
		return this.runs.get(id);
	}

	all(): Run[] {
		return [...this.runs.values()];
	}

	/** Every run, with the ones `restore` archived. */
	withArchived(): Run[] {
		return [...this.runs.values(), ...this.archived.values()];
	}

	live(): Run[] {
		return this.all().filter(isLive);
	}

	/** Why the queued `run` waits for a slot, set by the fork tool, read when a line is shown so it follows the current cause. */
	queueReason?: (run: Run) => string | undefined;

	/** The cold workers waiting on a stub build that have no live run yet. */
	waiting(): StubWaiter[] {
		const live = new Set(this.live().map((run) => run.name));
		return [...this.stubWaiters.values()].filter((waiter) => !live.has(waiter.name));
	}

	/** The live runs and the cold workers waiting on a stub build: everything that may still report. */
	pending(): (Run | StubWaiter)[] {
		return [...this.live(), ...this.waiting()];
	}

	/** Records the cold worker `waiter` as waiting on its stub, and tells the listeners and the members file. */
	addWaiter(waiter: StubWaiter): void {
		this.stubWaiters.set(waiter.name, waiter);
		this.notify(queuedRun(waiter));
	}

	/** Forgets the waiting cold worker `name`, and tells the listeners and the members file. */
	removeWaiter(name: string): void {
		const waiter = this.stubWaiters.get(name);
		if (waiter && this.stubWaiters.delete(name)) this.notify(queuedRun(waiter));
	}

	onChange(listener: (run: Run) => void): () => void {
		this.listeners.add(listener);
		return () => void this.listeners.delete(listener);
	}

	/** Replaces the runs with the saved records that `keep` accepts once the live ones are lost, where the last record of a run wins, and archives the rest. Writes the members file, so the lead stops showing the lost runs. Returns the runs that were still live in them, now lost. */
	restore(records: Run[], keep: (run: Run) => boolean = () => true): Run[] {
		this.runs.clear();
		this.archived.clear();
		for (const record of records) this.runs.set(record.id, { ...record });
		const lost = this.live();
		for (const run of lost) run.state = "lost";
		for (const run of this.all()) if (!keep(run)) {
			this.archived.set(run.id, run);
			this.runs.delete(run.id);
		}
		this.restored = lost.filter((run) => !runsElsewhere(run)).map((run) => run.id);
		this.writeMembers();
		return lost;
	}

	/** The ids of the runs the last `restore` found live and no other live pi process runs, once: a later call returns none until the next `restore`. */
	takeRestored(): string[] {
		const ids = this.restored;
		this.restored = [];
		return ids;
	}

	/** Moves the archived runs named `name` back into the runs, so a finished one can continue, unless a kept run has that name. */
	unarchive(name: string): void {
		if (this.all().some((run) => run.name === name)) return;
		for (const run of this.archived.values()) {
			if (run.name !== name) continue;
			this.archived.delete(run.id);
			this.runs.set(run.id, run);
		}
	}

	private notify(run: Run) {
		this.writeMembers();
		for (const listener of this.listeners) listener(run);
	}

	writeMembers() {
		if (this.membersFile) {
			try {
				const temp = `${this.membersFile}.tmp`;
				fs.writeFileSync(temp, JSON.stringify([...this.all().map((run) => ({ ...run, ...this.progress?.(run.id) })), ...this.waiting().map(queuedRun)]));
				fs.renameSync(temp, this.membersFile);
			} catch (error) {
				// shortcut: a missing run dir drops the update, since the team's lead removed it, so upgrade if the lead's widget must never lag
				if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
			}
		}
	}
}

const KEY = Symbol.for("pi-context.registry");

export function registryOf(): Registry {
	const holder = globalThis as { [KEY]?: object };
	const existing = holder[KEY];
	if (!existing) return (holder[KEY] = new Registry());
	if (!(existing instanceof Registry)) Object.setPrototypeOf(Object.assign(existing, { ...new Registry(), ...existing }), Registry.prototype);
	return existing as Registry;
}

/** The registry when pi-context is loaded, without creating one. */
export const forkRegistry = (): Registry | undefined => (globalThis as { [KEY]?: Registry })[KEY];

export type Start = { mode: ForkMode; entries?: readonly SessionEntry[]; message: string; model?: string; converted?: "re-seeded" | "cold" };

export type Claim = Start & {
	run?: Run;
	/** The lead's current branch as a seed, and its context size in tokens. */
	lead: () => { entries: readonly SessionEntry[]; tokens: number };
	/** Whether a warm copy of `tokens` of context costs no more than a cold start on a summary. */
	warmCheaper: (tokens: number) => boolean;
	/** The model a converted cold fork runs on, without which it stays warm. */
	coldModel?: string;
	/** A queued resume whose cache expired starts cold with a summary when it holds more tokens than this. */
	idleResumeTokens?: number;
	summarize: (entries: readonly SessionEntry[]) => Promise<string>;
	/** The cold fork's message, with the task's named refs rebuilt, given the summary of its seed. */
	coldMessage: (summary: string) => string;
	now?: number;
};

/** A warm fork whose seed's prompt cache expired while it waited for a slot starts on the lead's current branch up to its last tool call, whose cache is warm, when a warm copy costs no more than a cold summary, else cold on `coldModel` with a summary of its seed. A resume whose own cache expired while it waited starts cold on `coldModel`, or its own model, with a summary of its session when it holds more than `idleResumeTokens`. Every other fork starts as it was queued: a from-fork keeps its own session, which its task needs, and a cold fork, stub build or team starts from no cache. */
export async function claimStart({ run, lead, warmCheaper, coldModel, summarize, coldMessage, idleResumeTokens, now = Date.now(), ...start }: Claim): Promise<Start> {
	if (start.mode === "resume") return run && coldModel && idleResumeTokens !== undefined && (run.context ?? 0) > idleResumeTokens && cacheLeftMs(run, now) === 0 ? { mode: "cold", message: coldMessage(await summarize([])), model: run.model ?? coldModel, converted: "cold" } : start;
	if (start.mode !== "warm" || !run || run.stub || run.role === "team" || run.queuedAt === undefined || run.queuedAt + cacheLifetimeMs() > now) return start;
	const current = lead();
	const fromEnd = [...current.entries].reverse().findIndex((entry) => entry.type === "message" && entry.message.role === "assistant" && entry.message.content.some((block) => block.type === "toolCall"));
	const leadAt = [...current.entries].reverse().find((entry) => entry.type === "message" && entry.message.role === "assistant")?.timestamp;
	const leadCold = leadAt !== undefined && new Date(leadAt).getTime() + cacheLifetimeMs() <= now;
	if (!coldModel || (!leadCold && warmCheaper(current.tokens))) return { ...start, entries: current.entries.slice(0, current.entries.length - 1 - fromEnd), converted: "re-seeded" };
	return { mode: "cold", message: coldMessage(await summarize(start.entries ?? [])), model: coldModel, converted: "cold" };
}

/** The result line's note for a fork that waited for a slot from `queuedAt` to `startedAt`, naming how it started when its cache had expired. */
export const queueNote = (queuedAt: number, startedAt: number, converted?: Start["converted"]): string => `[queued ${Math.round((startedAt - queuedAt) / 60_000)}m${converted ? `: cache expired, ${converted === "cold" ? "started cold on a summary" : "re-seeded from the lead"}` : ""}]`;
