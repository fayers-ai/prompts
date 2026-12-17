// Tracks background fork runs: wakes an idle main session when one finishes, unless every finished run ended done or found-it and linked a PR to the work ask it staffs, outside a team and AFK, delivers results that arrive during a run at the end of its turn, holds a headless session until they finish and notes a fork that runs long.
// Config: llmPrompts.forks.checkInMinutes in pi settings (minutes a fork runs before the next tool result names it, default 15; 0 turns the note off) and llmPrompts.forks.checkInTurns (the next tool result names a fork each time its turns pass a multiple of this, default 25; 0 turns the note off)
// Env: PI_CONTEXT_HEADLESS (1 marks a session with a UI, such as an rpc client no user watches, as headless)
import { staffLine } from "./work/nudge.ts";
import type { ExtensionAPI, ExtensionContext, MessageRenderer, SessionEntry } from "@earendil-works/pi-coding-agent";
import { Box, Text } from "@earendil-works/pi-tui";
import { clickToOpen, forgetClick } from "./click-open.ts";
import { startReason } from "./start-reason.ts";
import { AUTO_RESUME_LIMIT, autoResumes, canResume, isLive, isWaiter, restartsCold, registryOf, runsElsewhere, sessionFileOf, type Registry, type Run } from "./registry.ts";
import { budgetTurns } from "./forks/budget.ts";
import { elapsed, type LiveView, type Watchable } from "./live-view.ts";
import { isTeam, ROLES } from "./roles.ts";
import { replyText, type Reply } from "./reply.ts";
import { isPaused, sendOrHold } from "./pause/index.ts";
import { afterSent, askLines, capDigest, collapseDigest, digestLine, needsLead, replyRef, sendNote, showsUser, wakeReason, writerNote, writerPrs, type DigestDetails } from "./wake.ts";
import { AFK_MODE_ENTRY } from "./afk-state.ts";
import { entriesOf } from "./branch.ts";
import { isHeadless } from "./headless/mode.ts";
import { RUN_TYPE, RunSaves, savedRuns, savedRunsIn } from "./run-saves.ts";
import { RESULTS_TYPE } from "./pace/growth.ts";
import { recordActual } from "./eta/actuals.ts";
import type { Usage } from "./runner.ts";

export { RESULTS_TYPE };

const digestFork = ({ name, outcome, state, ref, work, replyRef }: Run): DigestDetails["forks"][number] => ({ name, outcome, state, ref, ...(work && { work }), ...(replyRef && { replyRef }) });

/**
 * Shows a results message collapsed to a header line per fork that is not done, then its ASK and DENIED lines, then one line with the done forks, the running and queued counts and an expand hint, on the default custom message background.
 * A click toggles it. Expanded by ctrl+o, or without details, pi draws its full text.
 */
export const renderResults: MessageRenderer<DigestDetails> = (message, { expanded, outputPad, keyHint }, theme) => {
	const details = message.details;
	if (expanded) forgetClick(message);
	if (expanded || !details) return undefined;
	const collapsed = new Box(outputPad, 0, (text) => theme.bg("customMessageBg", text));
	const asks = typeof message.content === "string" ? askLines(message.content) : [];
	collapsed.addChild(new Text(`${collapseDigest(details, (color, text) => theme.fg(color, text), asks)}${theme.fg("dim", " \u00b7 ")}${keyHint("app.tools.expand", "to expand")}`, 0, 0));
	return clickToOpen(message, collapsed, outputPad);
};

type Steerable = Watchable & { steer(text: string): Promise<string | undefined>; holding?: boolean; idle?: boolean; dropped?: string[]; taken?: Promise<void> };
const DROPPED_PREVIEW_CHARS = 80;
const MAX_HOLD_MS = 2 * 60 * 60 * 1000;
const MINUTE_MS = 60_000;
const CHECK_IN_DEFAULTS = { checkInMinutes: 15, checkInTurns: 25 };
const checkInLine = (name: string, minutes: number, turns: number, passed: number | false, lastCall?: string, slowest: { call: string; ms: number }[] = []) => `[fork ${name}] ${passed ? `past ${passed} turns after ${minutes}m` : `still running after ${minutes}m, ${turns} turn${turns === 1 ? "" : "s"}`}${lastCall ? `, last call ${lastCall}` : ""}.${slowest.length ? ` Slowest steps: ${slowest.map(({ call, ms }) => `${call} ${elapsed(ms)}`).join(", ")}.` : ""} ${passed ? "Give it a turn budget with fork_steer turns, or split the task." : "Check on it with fork_steer, or stop it with fork_cancel."}`;

/** The fork pool of writers and teams, or of roles that do not write. */
export type Pool = "writer" | "reader";
const POOLS: Pool[] = ["writer", "reader"];

/** Each pool's fork limit, the forks running in it in the whole delegate tree when known, the work note, whether AFK is on, the live-fork target the AFK staff line stays under, whether the load gate is closed (no staff line then), for the digest's slots note, and the work ask a resumed fork staffs. */
export type Capacity = { limit: (pool: Pool) => number; live?: (pool: Pool) => number; workNote?: () => string; afk?: () => boolean; workFull?: () => boolean; target?: () => number; loadClosed?: () => boolean; queuedAsks?: () => string[]; workWakes?: () => boolean; resumedAsk?: (next: { name: string; task: string }, run: { name: string; task: string; work?: string }) => string | undefined };

/** The free writer and reader slots. Without a live count, a pool counts the `running` forks of its roles, and the stubs built for it. */
const freeSlots = (capacity: Capacity, running: { role: string; stub?: Pool | true }[]) => POOLS.map((pool) => Math.max(0, capacity.limit(pool) - (capacity.live?.(pool) ?? running.filter((run) => (typeof run.stub === "string" ? run.stub : ROLES[run.role as keyof typeof ROLES]?.writes ? "writer" : "reader") === pool).length)));

const AFK_SKILL_READ = /(^|\/)afk\/SKILL\.md$/;
const AFK_SKILL_COMMAND = /^(<skill name="afk"|\/skill:afk(\s|$))/;

/** Whether an `afk-mode` entry or `/skill:afk` turned AFK on in `entries` after the last `afk-mode` entry that turned it off, or the afk skill was read with no such entry since the last user message. */
export function afkOn(entries: readonly SessionEntry[]): boolean {
	let [on, ended] = [false, false];
	for (const entry of entries) {
		if (entry.type === "custom" && entry.customType === AFK_MODE_ENTRY) ended = !(on = (entry.data as { on: boolean }).on);
		if (entry.type !== "message") continue;
		const { role, content } = entry.message as { role: string; content: unknown };
		const blocks = Array.isArray(content) ? content : [{ type: "text", text: content }];
		if (role === "assistant" && blocks.some((block) => block.type === "toolCall" && block.name === "read" && AFK_SKILL_READ.test(String(block.arguments?.path ?? "")))) on ||= !ended;
		else if (role !== "user") continue;
		else if (((ended = false), blocks.some((block) => block.type === "text" && AFK_SKILL_COMMAND.test(String(block.text))))) on = true;
	}
	return on;
}

const nudgeKey = (content: string): string => content.split("\n").slice(1).join("\n") || content;

export class Background {
	private controllers = new Map<string, AbortController>();
	private children = new Map<string, Steerable>();
	private holding = false;
	/** Each started run's end, once its delegate has stopped and its landing is over. */
	private following = new Map<string, Promise<unknown>>();
	/** Ends the wait of `hold`, while one is running. */
	private releaseHold: (() => void) | undefined;
	/** Whether the latest run ended aborted or in an error. */
	private runFailed = false;
	/** The unread line of each run in a digest main has received but not yet settled on. */
	private delivered = new Map<string, string>();
	/** The idle nudge main last got since a fork last started or the user last wrote. */
	private nudged: string | undefined;
	/** The work note of the last digest footer, which the next footer leaves out while it is unchanged. A session start or compaction clears it. */
	digestWork = "";
	/** Whether main's session has no UI, where AFK adds no idle or staffing nudge. */
	headless = false;
	/** Whether the session is shutting down, where a finished run starts no turn. */
	closing = false;
	/** When each live fork was last noted as running long. */
	private checkedIn = new Map<string, { at: number; turns: number }>();
	private pi: Pick<ExtensionAPI, "sendMessage" | "appendEntry">;
	private registry: Registry;
	/** Shows the run's activity in the UI once its child is attached. */
	view: LiveView | undefined;
	/** Adds the free fork slots to the digest's live count, when set. */
	capacity: Capacity | undefined;
	/** The session file, where another pi process on this session saves the runs it runs. */
	sessionFile: string | undefined;

	constructor(pi: Pick<ExtensionAPI, "sendMessage" | "appendEntry">, registry: Registry = registryOf()) {
		this.pi = pi;
		this.registry = registry;
	}

	/** The signal that stops the background run. */
	track(runId: string): AbortSignal {
		const controller = new AbortController();
		this.controllers.set(runId, controller);
		return controller.signal;
	}

	/** Lets `shutdown` wait until the run has ended. */
	follow(runId: string, running: Promise<unknown>): void {
		const ended = running.then(undefined, () => undefined).finally(() => this.following.delete(runId));
		this.following.set(runId, ended);
	}

	/** Settles once the run's delegate, with its cleanup and landing, has ended. */
	ended(runId: string): Promise<unknown> | undefined {
		return this.following.get(runId);
	}

	/** Lets `steer` reach the run's child, and passes it the messages steered before it started. */
	attach(runId: string, child: Steerable): void {
		this.children.set(runId, child);
		this.view?.watch(runId, child);
		const { held, autoResumes: resumed } = this.registry.get(runId) ?? {};
		for (const message of held ?? []) void child.steer(message);
		void child.taken?.then(() => this.registry.get(runId)?.held && this.registry.update(runId, { held: undefined }));
		if (!held && !resumed) return;
		const stop = child.watch((record) => {
			if (record.type !== "message_end" || record.message?.role !== "assistant" || ["error", "aborted"].includes(record.message.stopReason ?? "")) return;
			this.registry.update(runId, { autoResumes: undefined, held: undefined });
			stop();
		});
	}

	/** Steers for a cold fork waiting for its stub: `waitFor` starts it, `takeWaiting` ends it and returns the messages for its run to hold. */
	private readonly waiting = new Map<string, string[]>();
	waitFor = (name: string) => void this.waiting.set(name, []);
	isWaiting = (name: string) => this.waiting.has(name);
	/** Drops a cold fork waiting for its stub, so it never starts. Returns whether one was waiting. */
	cancelWaiting = (name: string) => this.waiting.delete(name);
	takeWaiting = (name: string) => ((held) => (this.waiting.delete(name), held?.length ? held : undefined))(this.waiting.get(name));
	/** Sends a steering message to a live background run by name. A run whose child has not started its first prompt holds it, and one whose child finished its prompt queues it as its next task. The result says which. */
	async steer(name: string, message: string, next: { turns?: number; priority?: Run["nextPriority"] } = {}): Promise<string | undefined> {
		const live = this.registry.live().filter((run) => !run.stub);
		const run = live.find((candidate) => candidate.name === name);
		const child = run && this.children.get(run.id);
		if (run && (!child || child.holding)) {
			if (child) await child.steer(message);
			this.registry.update(run.id, { held: [...(run.held ?? []), message], ...(next.turns && { turnLimit: budgetTurns(this.registry, run.id, next.turns) }) });
			return `held the message for fork ${name} until it starts.`;
		}
		if (!child) return this.unstarted(name, message, live);
		if (child.idle) {
			if (run.next !== undefined) throw new Error(`fork ${name} finished its prompt and already has a task queued: ${run.next}. Run fork_cancel on the queued task first`);
			this.registry.update(run.id, { next: message, nextTurns: next.turns, nextPriority: next.priority });
			return `queued the message for fork ${name}: it starts as its next task after the fork replies.`;
		}
		const refused = await child.steer(message);
		if (refused) throw new Error(`fork ${name} did not take the message: ${refused}`);
		if (next.turns) this.registry.update(run.id, { turnLimit: budgetTurns(this.registry, run.id, next.turns) });
		return undefined;
	}

	/** Holds the message for a fork waiting for its stub, else throws that no such fork is live. */
	private unstarted(name: string, message: string, live: Run[]): string {
		if (this.waiting.get(name)?.push(message)) return `held the message for fork ${name} until it starts: it waits for its stub to finish.`;
		throw new Error(`no live background fork ${name}. Live forks: ${live.map((candidate) => candidate.name).join(", ") || "none"}`);
	}

	/** Names the held steering messages of the run that its child did not take, and forgets them. */
	private dropHeld(runId: string): string | undefined {
		const held = this.registry.get(runId)?.held;
		if (held) this.registry.update(runId, { held: undefined });
		const dropped = this.children.get(runId)?.dropped ?? held ?? [];
		return dropped.length ? `[held steers not delivered: ${dropped.map((message) => JSON.stringify(message.slice(0, DROPPED_PREVIEW_CHARS))).join(", ")}]` : undefined;
	}

	/** Records how a background run ended and gives main its digest. A cancelled run is ignored, and a stub that finished done is recorded without a message. A run that is not a stub also gets a row in the ETA actuals file, with `usage` as its tokens. */
	finish(ctx: Pick<ExtensionContext, "isIdle">, runId: string, patch: Partial<Run>, text: string | Reply, note?: string, usage?: Usage): void {
		this.controllers.delete(runId);
		this.nudged = undefined;
		const dropped = this.dropHeld(runId);
		this.children.delete(runId);
		const current = this.registry.get(runId);
		if (!current || !isLive(current)) return;
		const held = this.holding;
		const ended = { ...current, ...patch, prs: writerPrs(current, text), replyRef: replyRef(text), replyLine: (typeof text === "string" ? text : replyText(text)).split("\n")[0], autoResumes: undefined, endedAt: Date.now() };
		if (!ended.stub) recordActual(ended, usage);
		if (ended.stub && ended.state === "done") {
			this.registry.update(runId, ended);
			return;
		}
		const run = this.registry.update(runId, { ...ended, unread: [current.unread, digestLine(ended, text, [note, dropped, writerNote(ended, text, this.registry.all())].filter(Boolean).join(" ") || undefined)].filter(Boolean).join("\n") });
		if (!run) return;
		if (wakeReason(run) && !held && ctx.isIdle()) this.wake();
	}

	/** Stops a live background run by name. */
	cancel(name: string): (Run & { dropped?: string }) | undefined {
		return this.cancelRun(this.registry.live().find((live) => !live.stub && live.name === name)?.id);
	}

	/** Stops every live background run, and returns their names. */
	cancelAll(): string[] {
		return this.registry.live().flatMap((run) => (this.cancelRun(run.id) ? [run.name] : []));
	}

	/** Stops a live background run by id, with `dropped` naming the held steering messages it did not take. */
	cancelRun(runId: string | undefined): (Run & { dropped?: string }) | undefined {
		const run = runId && this.registry.live().find((live) => live.id === runId);
		if (!run) return undefined;
		this.controllers.get(run.id)?.abort();
		this.controllers.delete(run.id);
		const dropped = this.dropHeld(run.id);
		this.children.delete(run.id);
		const cancelled = this.registry.update(run.id, { state: "cancelled", endedAt: Date.now() });
		return cancelled && { ...cancelled, dropped };
	}

	/** The digest lines of the runs that finished since main last received them and the running and queued fork counts, with the work note only when it changed since the last digest, as a results message, or undefined. A line stays unread until the run that received it settles. The forks and a short footer for the collapsed view are in `details`. */
	digestMessage(): { customType: string; content: string; display: boolean; details: DigestDetails } | undefined {
		const unread = this.unreadRuns();
		if (!unread.length) return undefined;
		const { lines, received } = capDigest(unread, (run) => afterSent(run.unread!, this.delivered.get(run.id)), (ref, text) => this.pi.appendEntry("result-cap", { ref, text }));
		for (const run of received) this.delivered.set(run.id, run.unread!);
		this.view?.refresh();
		const live = this.registry.live();
		const queued = live.filter((run) => run.queued).length;
		const running = live.length - queued;
		const started = live.filter((run) => !run.queued);
		const work = this.workNote();
		const footer = `${running} fork${running === 1 ? "" : "s"} still running${queued ? `, ${queued} queued` : ""}.${this.slotsNote(started)}${work === this.digestWork ? "" : work}${this.staffNote(started)}`;
		this.digestWork = work;
		return { customType: RESULTS_TYPE, content: [...lines, footer].join("\n"), display: unread.some(showsUser), details: { forks: unread.map(digestFork), footer: `${running} running${queued ? ` \u00b7 ${queued} queued` : ""}` } };
	}

	/** Keeps the staff nudge quiet after a reload when the session's last results message is that nudge. */
	restoreNudged(entries: readonly { type?: string; customType?: string; content?: unknown }[]): void {
		const last = [...entries].reverse().find((entry) => entry.type === "custom_message" && entry.customType === RESULTS_TYPE);
		this.nudged = typeof last?.content === "string" && /^\d+ forks? running.* while AFK\./.test(last.content) ? nudgeKey(last.content) : undefined;
	}

	/** While AFK is on with a writer slot free, a results message telling main to staff open work: with no fork live here or in another pi process, or with forks live and work below its cap. It comes once per change in forks, slots or work, and again after a fork finishes, whatever starts the turn between. */
	idleNudge(): { customType: string; content: string; display: false } | undefined {
		if (isPaused()) return undefined;
		if (!this.capacity?.afk?.() || this.headless) return undefined;
		const live = this.registry.live();
		if (!live.length && this.runsLiveElsewhere()) return undefined;
		const [started, queued] = [live.filter((run) => !run.queued), live.filter((run) => run.queued).length];
		const staff = this.staffNote(started);
		if (!this.capacity.limit("writer") || (live.length && !staff)) return undefined;
		const content = `${started.length} fork${started.length === 1 ? "" : "s"} running${queued ? `, ${queued} queued,` : ""} while AFK.${this.slotsNote(started)}${this.workNote()}${staff}`;
		const key = nudgeKey(content);
		if (key === this.nudged) return undefined;
		this.nudged = key;
		return { customType: RESULTS_TYPE, content, display: false };
	}

	/** Whether another live pi process runs a fork: a lost run here, or one it started later, by the latest record that process saved to the session file. */
	private runsLiveElsewhere(): boolean {
		const saved = this.sessionFile ? savedRunsIn(this.sessionFile) : new Map<string, Run>();
		for (const run of this.registry.all()) if (run.state === "lost" && !saved.has(run.id)) saved.set(run.id, { ...run, state: "running" });
		return [...saved.values()].some((run) => isLive(run) && runsElsewhere(run));
	}

	/** A space and the capacity's work note, or "" with none. */
	private workNote(): string {
		const note = this.capacity?.workNote?.();
		return note ? ` ${note}` : "";
	}

	/** ` [slots: W writer, R reader free]`, with a nudge while AFK is on, a writer slot is free and work is at its cap, to `work wait` asks that only wait on CI, review or merge. "" with no capacity. */
	private slotsNote(running: { role: string; stub?: Pool | true }[]): string {
		const capacity = this.capacity;
		if (!capacity) return "";
		const [writer, reader] = freeSlots(capacity, running);
		return ` [slots: ${writer} writer, ${reader} reader free${writer && capacity.afk?.() && !this.headless && capacity.workFull?.() ? ", work full: with a writer slot free, `work wait` with on pr each ask whose fork finished and whose PR only waits on CI, review or merge" : ""}]`;
	}

	/** While AFK is on with a UI, a writer slot free and work below its cap, a newline and the line telling main it must staff each free writer slot, else "". */
	private staffNote(running: { role: string; stub?: Pool | true }[]): string {
		const capacity = this.capacity;
		const open = capacity?.afk?.() && !this.headless && !capacity.workFull?.() && !capacity.loadClosed?.();
		const [free] = open ? freeSlots(capacity!, running) : [0];
		const writer = Math.min(free, Math.max(0, (capacity?.target?.() ?? Infinity) - (POOLS.reduce((sum, pool) => sum + (capacity?.live?.(pool) ?? 0), 0) || running.length)));
		return writer ? `\n${staffLine(writer, capacity!.queuedAsks?.() ?? [])}` : "";
	}

	/** One line per live fork whose turns passed a further multiple of `turnLimit` (0 for none), or that ran `intervalMs` (0 for none) since it started or was last noted, with its turns, last tool call and slowest finished steps. A queued fork, or one with an `fai-prompts watch` call still running, is skipped. Undefined when none. */
	checkIns(intervalMs: number, turnLimit: number, now = Date.now()): string | undefined {
		const live = this.registry.live();
		for (const id of this.checkedIn.keys()) if (!live.some((run) => run.id === id)) this.checkedIn.delete(id);
		const lines = live.flatMap((run) => {
			const [{ turns, lastCall, watching, slowest }, checked] = [this.view?.progress(run.id) ?? { turns: 0, watching: false }, this.checkedIn.get(run.id) ?? { at: run.startedAt, turns: 0 }];
			const passed = turnLimit > 0 ? turns - (turns % turnLimit) : 0;
			if (run.queued || watching || (passed <= checked.turns && (intervalMs <= 0 || now - checked.at < intervalMs))) return [];
			this.checkedIn.set(run.id, { at: now, turns: Math.max(passed, checked.turns) });
			return [checkInLine(run.name, Math.floor((now - run.startedAt) / MINUTE_MS), turns, passed > checked.turns && passed, lastCall, slowest)];
		});
		return lines.length ? lines.join("\n") : undefined;
	}

	/** Whether main has received the run's current unread lines. */
	received(run: Run): boolean {
		return Boolean(run.unread) && this.delivered.get(run.id) === run.unread;
	}

	/** Notes whether a main run ended in an error. */
	noteRun(messages: { role: string; stopReason?: string }[]): void {
		this.runFailed = ["error", "aborted"].includes(messages.filter((message) => message.role === "assistant").at(-1)?.stopReason ?? "");
	}

	/** Once the main run settles, marks the results it received as read, unless it was aborted or failed. Returns whether it was aborted or failed. */
	settle(aborted: boolean): boolean {
		const failed = aborted || this.runFailed;
		for (const [id, line] of this.delivered) if (!failed && this.registry.get(id)?.unread?.startsWith(line)) this.registry.update(id, { unread: afterSent(this.registry.get(id)!.unread!, line) || undefined });
		this.delivered.clear();
		this.view?.refresh();
		return failed;
	}

	/** Waits until no run is pending or one newly needs main, or `maxMs` has passed. A run needs main when it ended or gained unread lines since the wait began or its last change, so an update to an ended run does not end the wait. A stub that ended done does not end the wait, as its children start next. Returns whether a run needs main or none is pending, so false after a timeout or `endHold`. */
	hold(maxMs = MAX_HOLD_MS): Promise<boolean> {
		if (!this.registry.pending().length) return Promise.resolve(true);
		this.holding = true;
		const seen = new Map(this.registry.all().map((run) => [run.id, { ...run }]));
		return new Promise<boolean>((resolve) => {
			const release = (woken = false) => {
				off();
				clearTimeout(timer);
				this.holding = false;
				this.releaseHold = undefined;
				resolve(woken);
			};
			const off = this.registry.onChange((run) => {
				const before = seen.get(run.id); seen.set(run.id, { ...run });
				if ((run.stub && run.state === "done") || (this.registry.pending().length && !(wakeReason(run) && (before?.state !== run.state || (run.unread && !before.unread?.includes(run.unread)))))) return;
				release(true);
			});
			const timer = setTimeout(release, maxMs);
			timer.unref();
			this.releaseHold = release;
		});
	}

	/** Whether main has no digest yet and a run may still report. */
	awaitsReport(): boolean {
		return !this.unreadRuns().length && this.registry.pending().length > 0;
	}

	/** Ends the wait of `hold` at once. */
	endHold() {
		this.releaseHold?.();
	}

	/** Stops every live background run and marks it lost, so the next session reports it, releases the wait of `hold`, and resolves once every run has ended. */
	async shutdown(): Promise<void> {
		this.closing = true;
		for (const run of this.registry.live()) {
			this.controllers.get(run.id)?.abort();
			this.controllers.delete(run.id);
			this.children.delete(run.id);
			this.registry.update(run.id, { state: "lost", endedAt: Date.now() });
		}
		this.releaseHold?.();
		await Promise.all(this.following.values());
	}

	/** The runs with digest lines main has not received, oldest first. */
	private unreadRuns(): Run[] {
		return this.registry.all().filter((run) => run.unread && this.delivered.get(run.id) !== run.unread).sort((a, b) => (a.endedAt ?? 0) - (b.endedAt ?? 0));
	}

	/** Whether the unread digest needs main to act: always in a team or while AFK is on, else when a run needs the lead or the capacity's work asks do. False with no unread digest. */
	digestWakes(): boolean {
		const unread = this.unreadRuns();
		if (!unread.length) return false;
		const work = Boolean(this.capacity?.workWakes?.());
		return isTeam() || Boolean(this.capacity?.afk?.()) || needsLead(unread) || work;
	}

	/** Steers the digest into main's turn, and starts a turn with it on an idle main when it needs main to act. */
	wake() {
		const wakes = this.digestWakes();
		const message = this.digestMessage();
		if (message) sendNote(this.pi, message, wakes && !this.closing);
	}
}

const lostNote = (run: Run, { endedBy, worktree, task, autoResumes: tries = 0 } = run) =>
	`${endedBy === "reload" ? "a /reload ended it" : "its session ended"} before it finished.${tries >= AUTO_RESUME_LIMIT ? ` It stopped resuming by itself after ${tries} tries without a reply.` : ""}${worktree ? ` Its worktree ${worktree} is kept.` : ""}${canResume(run) ? ` fork_resume ${run.name} continues it.` : " It cannot resume: start it again with fork."} Task: ${task}`;

/** How many of the newest restored runs stay in the registry to continue; `Registry.unarchive` brings back an older one. */
export const RECENT_RUNS_KEPT = 50;

/** Whether a restored run stays in the registry: live, unread, queued, a lost cold worker that restarts from its task, or lost or among `recent` with files a `fork_resume` continues from. */
const isRetained = (run: Run, recent: Set<string>): boolean =>
	isLive(run) || Boolean(run.unread || run.queued) || restartsCold(run) || ((run.state === "lost" || recent.has(run.id)) && Boolean(run.files && sessionFileOf(run.files, Boolean(run.model))));

/** Hooks that deliver the digest, hold a session without a UI, and save and restore the runs across sessions. */
export function registerBackgroundHooks(pi: ExtensionAPI, background: Background, registry: Registry = registryOf()) {
	let stopSaving: (() => void) | undefined, runSaves = new RunSaves();
	const save = (run: Run) => {
		if (isWaiter(run)) return;
		try {
			runSaves.save(run, (data) => pi.appendEntry(RUN_TYPE, data));
		} catch {
			stopSaving?.();
			stopSaving = undefined;
		}
	};

	pi.on("session_start", (event, ctx) => {
		background.sessionFile = ctx.sessionManager.getSessionFile?.();
		background.headless = isHeadless(ctx);
		background.closing = false;
		stopSaving?.();
		const entries = entriesOf(ctx.sessionManager);
		background.restoreNudged(entries);
		background.digestWork = "";
		const latest = savedRuns(entries, RUN_TYPE, runSaves);
		const runs = [...latest.values()].filter((run) => !isWaiter(run));
		const recent = new Set(runs.slice(-RECENT_RUNS_KEPT).map((run) => run.id));
		const lost = registry.restore(runs, (run) => isRetained(run, recent));
		for (const run of lost) {
			if (runsElsewhere(run)) {
				sendOrHold(pi, { customType: RESULTS_TYPE, content: `fork ${run.name} is running in pid ${run.pid}.`, display: false }, { deliverAs: "nextTurn" });
				continue;
			}
			save(run);
			if (autoResumes(run, startReason(event.reason, background.sessionFile))) continue;
			sendOrHold(pi, { customType: RESULTS_TYPE, content: digestLine(run, lostNote(run)), display: true, details: { forks: [digestFork(run)], wakes: false } }, { deliverAs: "nextTurn" });
		}
		stopSaving = registry.onChange(save);
	});

	pi.on("session_compact", () => void (background.digestWork = ""));
	pi.on("session_shutdown", async ({ reason }) => {
		for (const run of registry.live()) registry.update(run.id, { endedBy: reason });
		stopSaving?.();
		stopSaving = undefined;
		const stopped = background.shutdown();
		if (isTeam()) await stopped;
	});

	pi.on("before_agent_start", () => {
		const message = background.digestMessage();
		return message ? { message: { ...message, details: { ...message.details, wakes: false } } } : undefined;
	});

	pi.on("tool_result", (event) => {
		if (event.parentToolCallId) return;
		const { checkInMinutes, checkInTurns } = { ...CHECK_IN_DEFAULTS, ...(pi.getSettings?.() as { llmPrompts?: { forks?: { checkInMinutes?: number; checkInTurns?: number } } } | undefined)?.llmPrompts?.forks };
		const note = background.checkIns(checkInMinutes * MINUTE_MS, checkInTurns);
		return note ? { content: [...event.content, { type: "text" as const, text: note }], structuredContent: event.structuredContent } : undefined;
	});

	pi.on("turn_end", (event) => {
		if (!["aborted", "error"].includes((event.message as { stopReason?: string }).stopReason ?? "")) background.wake();
	});

	pi.on("agent_end", (event) => background.noteRun(event.messages));

	/** A message sent to a session that holds for its runs ends the hold, so the session acts on it now. */
	pi.on("input", (event) => {
		if (event.source !== "extension") setTimeout(() => background.endHold());
	});

	pi.on("agent_settled", (event) => {
		if (!background.settle(event.aborted)) background.wake();
	});

	pi.on("agent_before_settle", async (event, ctx) => {
		if (isPaused()) return undefined;
		const headless = isHeadless(ctx);
		if (headless || isTeam()) {
			const until = Date.now() + MAX_HOLD_MS;
			while (background.awaitsReport() && Date.now() < until && await background.hold(until - Date.now()));
		}
		const wakes = background.digestWakes();
		const digest = background.digestMessage();
		const message = digest ?? background.idleNudge();
		if (!message) return undefined;
		return { entries: [...event.entries, { type: "custom_message" as const, ...message }], continue: !digest || wakes || headless };
	});
}
