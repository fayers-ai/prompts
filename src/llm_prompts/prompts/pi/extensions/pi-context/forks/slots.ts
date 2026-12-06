// Lets a capped number of forks run at once across a root session and its delegates, in order of prompt cache deadline.
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

const SLOT_POLL_MS = 1000;
/** How long a process waits before it refills a slot it freed, so other processes' waiters, which poll every SLOT_POLL_MS, get it first. */
const SLOT_GRACE_MS = 1.5 * SLOT_POLL_MS;

let rootSlotsDir: string | undefined;

/** The slot directory the root session makes and passes to its delegates in PI_CONTEXT_SLOTS_DIR, removed when the root session exits. */
export const sharedSlotsDir = (): string => {
	if (process.env.PI_CONTEXT_SLOTS_DIR) return process.env.PI_CONTEXT_SLOTS_DIR;
	if (!rootSlotsDir) {
		rootSlotsDir = path.join(getAgentDir(), "pi-context", "slots", randomUUID());
		const dir = rootSlotsDir;
		process.once("exit", () => fs.rmSync(dir, { recursive: true, force: true }));
	}
	return rootSlotsDir;
};

const TEAM_MARK = " team";

export const TEAM_LIMIT_ERROR = "A team needs [forks] max_live of 2 or more in config.toml.";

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

/** When a waiter's prompt cache expires, or infinity once it has, so waiters with a live cache start first. */
const liveDeadline = (deadline: number): number => (deadline > Date.now() ? deadline : Number.POSITIVE_INFINITY);

/** Lets at most `limit()` jobs run at once across every process that shares the slot files in `dir`, the root session and its delegates: the rest wait in order and start as a running one ends, first giving the freed slot to other processes' waiters, which each leave a `wait-` file in `dir` holding their pid and earliest deadline, for SLOT_GRACE_MS, unless a waiter here has an earlier deadline. A team's slot file ends in TEAM_MARK, and teams hold at most `limit() - 1` slots, so teams that wait on their members cannot fill every slot. */
export class Slots {
	private waiting: (((slot: string) => void) & { team: boolean; deadline: number; fail: (error: Error) => void })[] = [];
	private poll: ReturnType<typeof setInterval> | undefined;
	private graceUntil = 0;

	private limit: () => number;
	private dir: string;
	private waitFile: string;

	constructor(limit: () => number, dir = sharedSlotsDir()) {
		this.limit = limit;
		this.dir = dir;
		this.waitFile = path.join(dir, `wait-${randomUUID()}`);
	}

	/** The jobs that run now in every process sharing `dir`. */
	get live(): number {
		return this.held().length;
	}

	/** Whether a job, or a `team` job, started now would have to wait. */
	full(team = false): boolean {
		return this.ahead() || Date.now() < this.graceUntil || this.live >= this.limit() || (team && this.teamsCapped());
	}

	/** Whether a waiting job could take a free slot first: one that is not a team, or a team while the team cap allows it. */
	private ahead(): boolean {
		return this.waiting.some((start) => !start.team) || (this.waiting.length > 0 && !this.teamsCapped());
	}

	/** Whether teams hold `limit() - 1` slots, so no other team may start. */
	private teamsCapped(): boolean {
		return this.teams() >= this.limit() - 1;
	}

	/** Runs `job` once a slot is free, and a `team` job also once teams hold fewer than `limit() - 1` slots. Waiting jobs start in order of `deadline`, when the prompt cache they start from expires, and jobs without one start last. A `signal` that aborts while the job waits rejects it without starting it. */
	async run<T>(job: (slot: string) => Promise<T>, signal?: AbortSignal, team = false, deadline = Number.POSITIVE_INFINITY): Promise<T> {
		const slot =
			(!this.ahead() && this.claim(team)) ||
			(await new Promise<string>((resolve, reject) => {
				const settle = <A>(end: (value: A) => void) => (value: A) => {
					signal?.removeEventListener("abort", leave);
					end(value);
				};
				const start = Object.assign(settle(resolve), { team, deadline, fail: settle(reject) });
				const leave = () => {
					this.waiting.splice(this.waiting.indexOf(start), 1);
					this.drain();
					reject(signal?.reason);
				};
				this.waiting.splice(this.waiting.filter((waiter) => liveDeadline(waiter.deadline) <= liveDeadline(deadline)).length, 0, start);
				signal?.addEventListener("abort", leave, { once: true });
				this.markWaiting();
				this.poll ??= setInterval(() => this.drain(), SLOT_POLL_MS);
			}));
		try {
			return await job(slot);
		} finally {
			fs.rmSync(slot, { force: true });
			if (this.othersDeadline() <= liveDeadline(this.waiting[0]?.deadline ?? Number.POSITIVE_INFINITY)) {
				this.graceUntil = Date.now() + SLOT_GRACE_MS;
				setTimeout(() => this.drain(), SLOT_GRACE_MS).unref();
			} else this.drain();
		}
	}

	/** Takes a free slot file, or undefined when every slot is held. A slot whose process has exited is free. Shortcut: two processes that free the same exited slot at once can both take it, upgrade to a lock if that overrun matters. */
	private claim(team: boolean): string | undefined {
		if (Date.now() < this.graceUntil || (team && this.teamsCapped())) return undefined;
		fs.mkdirSync(this.dir, { recursive: true });
		for (let slot = 0; slot < this.limit(); slot++) {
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
		fs.writeFileSync(this.waitFile, `${process.pid} ${liveDeadline(this.waiting[0].deadline)}`);
	}

	/** The earliest deadline of a job another Slots sharing `dir` has waiting, infinity for a job without one, or NaN when none waits. */
	private othersDeadline(): number {
		return fs.readdirSync(this.dir).map((name) => path.join(this.dir, name)).filter((file) => path.basename(file).startsWith("wait-") && file !== this.waitFile && holderRuns(file)).map((file) => liveDeadline(Number(textOf(file).split(" ")[1]) || Number.POSITIVE_INFINITY)).sort((a, b) => a - b)[0] ?? Number.NaN;
	}

	/** The slot files a running process holds. */
	private held(): string[] {
		return fs.existsSync(this.dir) ? fs.readdirSync(this.dir).filter((name) => /^\d+$/.test(name) && holderRuns(path.join(this.dir, name))).map((name) => path.join(this.dir, name)) : [];
	}

	/** The slots running teams hold. */
	private teams(): number {
		return this.held().filter((file) => textOf(file).endsWith(TEAM_MARK)).length;
	}

	/** Starts the waiting jobs in order of their live deadline while slots are free, skipping teams while the team cap is reached, polling for slots other processes free until none waits. */
	private drain(): void {
		this.waiting.sort((a, b) => liveDeadline(a.deadline) - liveDeadline(b.deadline) || 0);
		for (let at = 0; at < this.waiting.length; ) {
			if (this.waiting[at].team && this.limit() < 2) {
				this.waiting.splice(at, 1)[0].fail(new Error(TEAM_LIMIT_ERROR));
				continue;
			}
			const slot = this.claim(this.waiting[at].team);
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
