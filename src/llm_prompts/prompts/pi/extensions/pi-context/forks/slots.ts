// Lets a capped number of forks run at once across a root session and its delegates, in order of priority and prompt cache deadline, and holds normal and low forks while the machine load is high.
// Config: pi-context/forks.json in the pi agent directory, written by fai-prompts install: `maxLoadPerCore` from `max_load_per_core` under `[tuning]` in config.toml (the load per core over which only urgent jobs start, default 1.5)
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Type } from "typebox";
import { installedSetting } from "../installed.ts";
import { stateDir } from "../state/dir.ts";

/** How often a waiter polls the slot files. A process waits 1.5 polls before it refills a slot it freed, so other processes' waiters get it first. */
export const SLOT_POLL = { ms: 1000 };
const graceMs = () => 1.5 * SLOT_POLL.ms;

let rootSlotsDir: string | undefined;

/** The slot directory the root session makes and passes to its delegates in PI_CONTEXT_SLOTS_DIR, removed when the root session exits. */
export const sharedSlotsDir = (): string => {
	if (process.env.PI_CONTEXT_SLOTS_DIR) return process.env.PI_CONTEXT_SLOTS_DIR;
	if (!rootSlotsDir) {
		rootSlotsDir = stateDir(undefined, "slots", randomUUID());
		const dir = rootSlotsDir;
		process.once("exit", () => fs.rmSync(dir, { recursive: true, force: true }));
	}
	return rootSlotsDir;
};

const TEAM_MARK = " team";

export const TEAM_LIMIT_ERROR = "A team needs a writer pool of 2 or more: set [forks] max_live in config.toml.";

/** Whether the process whose pid the slot file `file` holds still runs, taking a file not yet holding a pid as held. */
const holderRuns = (file: string): boolean => {
	try {
		const pid = Number.parseInt(fs.readFileSync(file, "utf8"), 10);
		if (!Number.isNaN(pid)) process.kill(pid, 0);
		return true;
	} catch (error) {
		return (error as NodeJS.ErrnoException).code === "EPERM";
	}
};

/** The text of slot or wait file `file`, empty once its process removed it. */
const textOf = (file: string): string => {
	try {
		return fs.readFileSync(file, "utf8");
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return "";
		throw error;
	}
};

/** How soon a fork starts: an urgent one before every other queued fork, and one slot over the cap when none is free. */
export type Priority = "urgent" | "normal" | "low";
const PRIORITY_RANK: Record<Priority, number> = { urgent: 0, normal: 1, low: 2 };
export const loadPerCore = () => os.loadavg()[0] / os.availableParallelism();
export const PRIORITY_PARAM = Type.Optional(Type.Union([Type.Literal("urgent"), Type.Literal("normal"), Type.Literal("low")], { description: `How soon it gets a slot: urgent starts before every queued normal or low fork, takes one slot over its pool's limit (max_live for writers and teams, max_readers for the rest) when none is free and ignores the machine load. normal (default) and low forks of any role wait while the 1-minute load average per core is over ${installedSetting("maxLoadPerCore")}. A team's first member ignores the machine load` }));

/** When a waiter's prompt cache expires, or infinity once it has, so waiters with a live cache start first. */
const liveDeadline = (deadline: number): number => (deadline > Date.now() ? deadline : Number.POSITIVE_INFINITY);
/** Orders waiters by priority, then by live deadline. */
const waitOrder = (a: { priority: Priority; deadline: number }, b: { priority: Priority; deadline: number }): number => PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority] || liveDeadline(a.deadline) - liveDeadline(b.deadline) || 0;

/** Lets at most `limit()` jobs run at once across every process that shares the slot files in `dir`, the root session and its delegates: the rest wait in order of priority and start as a running one ends, first giving the freed slot to other processes' waiters, which each leave a `wait-` file in `dir` holding their pid and the deadline and priority of their first waiter, for 1.5 polls of SLOT_POLL, unless a waiter here comes first in order of priority and deadline. No job takes a slot while another process's first waiter comes before it in that order. A team's slot file ends in TEAM_MARK, and teams hold at most `limit() - 1` slots, so teams that wait on their members cannot fill every slot. An urgent job may take one slot over `limit()` and ignores the load. Other jobs wait while `load()` is over MAX_LOAD_PER_CORE. */
export class Slots {
	private waiting: (((slot: string) => void) & { team: boolean; deadline: number; priority: Priority; tag?: string; fail: (error: Error) => void })[] = [];
	private poll: ReturnType<typeof setInterval> | undefined;
	private graceUntil = 0;

	private limit: () => number;
	private dir: string;
	private waitFile: string;
	private load: () => number;

	constructor(limit: () => number, dir = sharedSlotsDir(), load = loadPerCore) {
		this.limit = limit;
		this.dir = dir;
		this.load = load;
		this.waitFile = path.join(dir, `wait-${randomUUID()}`);
	}

	/** The slots held by anything but a team lead. */
	get members(): number {
		return this.live - this.teams();
	}

	/** The jobs that run now in every process sharing `dir`. */
	get live(): number {
		return this.held().length;
	}

	/** Whether the load per core is over the 1-minute load average per core in `maxLoadPerCore`, so only urgent jobs start. */
	get overloaded(): boolean {
		return this.load() > installedSetting("maxLoadPerCore");
	}

	/** Whether a job, or a `team` job, of `priority` started now would have to wait. */
	full(team = false, priority: Priority = "normal"): boolean {
		return this.ahead(priority) || !this.mayClaim(team, priority);
	}

	/** Whether a waiting job of `priority` or higher could take a free slot first: one that is not a team, or a team while the team cap allows it. */
	private ahead(priority: Priority, before?: number): boolean {
		const rivals = before === undefined ? this.waiting.filter((start) => PRIORITY_RANK[start.priority] <= PRIORITY_RANK[priority]) : this.waiting.slice(0, before);
		return rivals.some((start) => !start.team) || (rivals.length > 0 && !this.teamsCapped());
	}

	/** Why a job of `priority` and `deadline` may not take a slot now, with the current value and limit, or undefined when it may: no other process's waiter comes before it, and an urgent one while fewer than `limit() + 1` run, any other while fewer than `limit()` run, outside the grace time and the load allows. `pool` names the slots in the text. */
	private blocker(team: boolean, priority: Priority, deadline = Number.POSITIVE_INFINITY, pool = "slot"): string | undefined {
		const urgent = priority === "urgent";
		const cap = this.limit() + Number(urgent);
		const other = this.othersFirst();
		if (team && this.teamsCapped()) return `no team slot (${this.teams()}/${Math.max(0, this.limit() - 1)})`;
		if (other && waitOrder(other, { priority, deadline }) < 0) return "another session's fork goes first";
		if (this.live >= cap) return `no ${pool} slot (${this.live}/${cap})`;
		if (urgent) return undefined;
		if (Date.now() < this.graceUntil) return "giving other sessions' forks the freed slot";
		return this.overloaded ? `load ${this.load().toFixed(1)}/core over ${installedSetting("maxLoadPerCore")}` : undefined;
	}

	/** Whether a job of `priority` and `deadline` may take a slot now. */
	private mayClaim(team: boolean, priority: Priority, deadline = Number.POSITIVE_INFINITY): boolean {
		return !this.blocker(team, priority, deadline);
	}

	/** Why a job of `priority` waits now, with the current value and limit, or undefined when nothing holds it. A job queued here under `tag` waits for the fork queued before it. Without a queued `tag`, any fork of its priority or higher counts. `pool` names the slots in the text. */
	waitReason(team: boolean, priority: Priority, pool: string, deadline = Number.POSITIVE_INFINITY, tag?: string): string | undefined {
		const at = tag === undefined ? -1 : this.waiting.findIndex((start) => start.tag === tag);
		return this.blocker(team, priority, deadline, pool) ?? (this.ahead(priority, at < 0 ? undefined : at) ? "queued forks go first" : undefined);
	}

	/** Whether teams hold `limit() - 1` slots, so no other team may start. */
	private teamsCapped(): boolean {
		return this.teams() >= this.limit() - 1;
	}

	/** Runs `job` once a slot is free, and a `team` job also once teams hold fewer than `limit() - 1` slots. Waiting jobs start in order of `priority`, then of `deadline`, when the prompt cache they start from expires, and jobs without one start last. A `signal` that aborts while the job waits rejects it without starting it. */
	async run<T>(job: (slot: string) => Promise<T>, signal?: AbortSignal, team = false, deadline = Number.POSITIVE_INFINITY, priority: Priority = "normal", tag?: string): Promise<T> {
		const slot =
			(!this.ahead(priority) && this.claim(team, priority, deadline)) ||
			(await new Promise<string>((resolve, reject) => {
				const settle = <A>(end: (value: A) => void) => (value: A) => {
					signal?.removeEventListener("abort", leave);
					end(value);
				};
				const start = Object.assign(settle(resolve), { team, deadline, priority, tag, fail: settle(reject) });
				const leave = () => {
					this.waiting.splice(this.waiting.indexOf(start), 1);
					this.drain();
					reject(signal?.reason);
				};
				this.waiting.splice(this.waiting.filter((waiter) => waitOrder(waiter, start) <= 0).length, 0, start);
				signal?.addEventListener("abort", leave, { once: true });
				this.markWaiting();
				this.poll ??= setInterval(() => this.drain(), SLOT_POLL.ms);
			}));
		try {
			return await job(slot);
		} finally {
			fs.rmSync(slot, { force: true });
			const other = this.othersFirst();
			if (other && (!this.waiting[0] || waitOrder(other, this.waiting[0]) <= 0)) {
				this.graceUntil = Date.now() + graceMs();
				setTimeout(() => this.drain(), graceMs()).unref();
			} else this.drain();
		}
	}

	/** Takes a free slot file, or undefined when every slot is held, with the one slot over `limit()` for an urgent job only. A slot whose process has exited is free. Shortcut: two processes that free the same exited slot at once can both take it, upgrade to a lock if that overrun matters. */
	private claim(team: boolean, priority: Priority, deadline?: number): string | undefined {
		if (!this.mayClaim(team, priority, deadline)) return undefined;
		fs.mkdirSync(this.dir, { recursive: true });
		for (let slot = 0; slot < this.limit() + Number(priority === "urgent"); slot++) {
			const file = path.join(this.dir, String(slot));
			if (fs.existsSync(file) && !holderRuns(file)) fs.rmSync(file, { force: true });
			try {
				fs.writeFileSync(file, `${process.pid}${team ? TEAM_MARK : ""}`, { flag: "wx" });
				return file;
			} catch (error) {
				if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
			}
		}
		return undefined;
	}

	/** Leaves this process's `wait-` file while a waiter could claim a free slot, and removes it while every waiter is a team held by the team cap, so other processes give no grace for it. */
	private markWaiting(): void {
		if (this.waiting.every((start) => start.team) && this.teamsCapped()) {
			fs.rmSync(this.waitFile, { force: true });
			return;
		}
		fs.mkdirSync(this.dir, { recursive: true });
		fs.writeFileSync(this.waitFile, `${process.pid} ${liveDeadline(this.waiting[0].deadline)} ${this.waiting[0].priority}`);
	}

	/** The first in order of priority and deadline of the jobs other Slots sharing `dir` have waiting, or undefined when none waits. */
	private othersFirst(): { priority: Priority; deadline: number } | undefined {
		const waiters = (fs.existsSync(this.dir) ? fs.readdirSync(this.dir) : []).map((name) => path.join(this.dir, name)).filter((file) => path.basename(file).startsWith("wait-") && file !== this.waitFile && holderRuns(file)).map((file) => textOf(file).split(" ")).map(([, deadline, priority]) => ({ deadline: Number(deadline) || Number.POSITIVE_INFINITY, priority: Object.hasOwn(PRIORITY_RANK, priority) ? (priority as Priority) : "normal" }));
		return waiters.sort(waitOrder)[0];
	}

	/** The slot files a running process holds. */
	private held(): string[] {
		return fs.existsSync(this.dir) ? fs.readdirSync(this.dir).filter((name) => /^\d+$/.test(name) && holderRuns(path.join(this.dir, name))).map((name) => path.join(this.dir, name)) : [];
	}

	/** The slots running teams hold. */
	private teams(): number {
		return this.held().filter((file) => textOf(file).endsWith(TEAM_MARK)).length;
	}

	/** Starts the waiting jobs in order of priority, then of live deadline, while slots are free and the load allows, skipping teams while the team cap is reached, polling for slots other processes free until none waits. */
	private drain(): void {
		this.waiting.sort(waitOrder);
		for (let at = 0; at < this.waiting.length; ) {
			if (this.waiting[at].team && this.limit() < 2) {
				this.waiting.splice(at, 1)[0].fail(new Error(TEAM_LIMIT_ERROR));
				continue;
			}
			const slot = this.claim(this.waiting[at].team, this.waiting[at].priority, this.waiting[at].deadline);
			if (slot) this.waiting.splice(at, 1)[0](slot);
			else if (this.waiting[at].team && this.teamsCapped()) at++;
			else break;
		}
		if (this.waiting.length) {
			this.markWaiting();
			return;
		}
		clearInterval(this.poll);
		this.poll = undefined;
		fs.rmSync(this.waitFile, { force: true });
	}
}
