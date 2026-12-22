// Tracks the user's asks of this session in a file with a cap on how many are in progress, shows them above the editor, and offers a new session the open asks of ended sessions in the same repo. Tracks the state of each ask's linked GitHub PRs and issues through `fai-prompts watch`, after checking through `gh api` that each exists, and of links other extensions read through the `work:link-sources` event channel, and tells the lead when a linked PR fails CI, conflicts, leaves the merge queue, gets blocked or merges, or a linked issue gets comments or a fixing PR, closes or reopens, and shows an ask waiting on a PR that waits on a review GitHub requires, or else carries the `pending:approval` label, as `approval`, telling the lead (unless `pin_user_approval` under `[work]` in config.toml is off) to pin an ask for the user's approval once two reads in a row show it at the same head. Queued asks are ordered by the Priority score of their linked issues, read through `fai-prompts issue priority`, unless moved by hand. A merge alone does not start the lead's turn.
// Config: maxWork in pi-context/forks.json, or its value in the forks.json projects map for the directory holding the cwd (see pi-context/fork.ts). contribute (the repos ContributeGuard manages and its ready command, which the merge-queue wake note names for a PR in one of them) in pi-context/forks.json. ownRepos in pi-context/forks.json (from `own_repos` under `[work]` in config.toml): a fork or `work start` on an ask whose work is in a repo that one of these patterns matches and has no linked issue is refused with the `work link` fix, `work add` without an issue ref refuses it the same way unless the type is research, chore or fix, and the work note lists such asks. `work link` of an issue (also on `work add` and from a fork) is refused while another live session's doing or waiting ask links it, as is a start or wait of such a queued ask. Asks are stored in work/<sha1 of the git toplevel>/<session id>.json in the pi agent directory.
// Env: PI_CONTEXT_CHILD (set in a delegate, which tracks no asks), PI_CONTEXT_WORK_FILE and PI_CONTEXT_WORK_KEY (set in a fork that staffs an ask: its work tool may link, unlink, wait on pr and done that one ask, under a lock file next to the ask file), PI_CONTEXT_STREAM_RETRY_MS (how long after a failed link stream it starts again, 30000 by default)
// Tools: work
// Features: work-pr-events
// Keys: ctrl+shift+l expands or collapses the work list, collapsed by default to one line that names the asks waiting on approval and with failed CI.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";
import path from "node:path";
import { Type } from "typebox";
import { registerForkWork } from "./pi-context/work/fork/fork-work.ts";
import { withLock, withLockSync } from "./pi-context/work/fork/lock.ts";
import { detach } from "./core/detached.js";
import { openAsks } from "./pending-asks.ts";
import { branchOf } from "./pi-context/branch.ts";
import { maxWork } from "./pi-context/fork.ts";
import { PANEL_SET_EVENT, panel } from "./pi-context/panel.ts";
import { forkRegistry } from "./pi-context/registry.ts";
import { collapsedMeta, registerWorkCollapse } from "./pi-context/work/view/collapse.ts";
import { endedWork, pickup } from "./pi-context/work/ended.ts";
import { keysMissingIssue, missingIssueNote, useIssueNotes } from "./pi-context/work/issue-note.ts";
import { rankQueue } from "./pi-context/work/rank/priority.ts";
import { claimIssue, holdsIssues, isClaimRefusal } from "./pi-context/work/claim/claim.ts";
import { useOpenLinks } from "./pi-context/work/open-link.ts";
import { sendNote } from "./pi-context/wake.ts";
import { duplicateOf, idleWaiting } from "./pi-context/work/stale/rows.ts";
import { staleMessage, type StaleAsk } from "./pi-context/work/stale/note.ts";
import { AuthRejected, tokenRejected, useTokenNote } from "./pi-context/work/proc/token.ts";
import { applyStates, pinnedFor, checkLink, closingIssue, firstUnread, issuesWaitable, linkBadge, linkMarkdown, linkReason, linkInterval, LINK_REFRESH_MS, type Link, openPrs, linksLanded, prsReady, prsUnread, prsWaitable, readStates, refLinks, resolveLink, streamed, streamStates, useLinkSources } from "./pi-context/work/links.ts";
import { scheduleLinkReads } from "./pi-context/work/link/schedule.ts";
import { useWatched } from "./pi-context/work/watch/watched.ts";
import { active, askOf, counted, forked, type Fork, keysOf, ownForks, shownStatus, workGroups } from "./pi-context/work/rows.ts";
import { addDiscovered } from "./pi-context/work/discover/add.ts";
import { discoveredRef, dropSkip } from "./pi-context/work/discover/skip.ts";
import { fileOf, readFile, writeFile, type WorkRow } from "./pi-context/work/store.ts";
import { recordMainTools } from "./pi-context/registry.ts";
import { staffEta, WORK_TYPES } from "./pi-context/eta/key.ts";
import { withMembers } from "./pi-context/forks/session.ts";
import { readTable } from "./pi-context/eta/table.ts";

export type { WorkRow };

const WIDGET_KEY = "work";
const PICKUP_TYPE = "work-pickup";
export const LINKS_TYPE = "work-links";
const KEY_PATTERN = /^[a-z0-9][a-z0-9._-]{0,39}$/;
type Session = Pick<ExtensionContext, "cwd" | "sessionManager">;

/** The asks of this session, in the order they were added. */
export const sessionWork = ({ cwd, sessionManager }: Session): WorkRow[] => readFile(fileOf(cwd, sessionManager.getSessionId())).rows;

/** The ask a finished fork staffs on its `next` task: the one ask that task names, else the fork's earlier work key, else the one ask its earlier task named. */
export const resumedAsk = (ctx: Session, next: Fork, run: Fork) => {
	const rows = sessionWork(ctx);
	return askOf(rows, next) ?? run.work ?? askOf(rows, run);
};

const STATUS_COLOR = { doing: "accent", closing: "accent", queued: "dim", waiting: "warning", approval: "error" } as const;

const capLine = (rows: WorkRow[], key: string) =>
	`We're already working on ${active(rows)} things: ${counted(rows).join(", ")}. I've queued ${key} and will start it when one finishes.`;

/** The work cap of the session of `ctx`. */
export const workCap = (ctx: Session) => maxWork(undefined, ctx.cwd, ctx.sessionManager.getSessionId());
/** Whether this session's doing asks fill the work cap. */
export const workFull = (ctx: Session) => active(sessionWork(ctx)) >= workCap(ctx);

let staleSeen = new Set<string>();

/** Whether this session's asks need the lead to act: one went stale since the last call, or a queued one can start. */
export function workWakes(ctx: Session): boolean {
	const stale = staleAsks(ctx, true).map(({ key, reason }) => `${key} ${reason}`);
	const fresh = stale.some((line) => !staleSeen.has(line));
	staleSeen = new Set(stale);
	return fresh || Boolean(nextLine(sessionWork(ctx), ctx));
}

/** `[work: A/N | queued: c]` for the asks of this session, or "" when none is open. */
export function workNote(ctx: Session): string {
	const rows = sessionWork(ctx);
	if (!rows.some((row) => row.status !== "done")) return "";
	const queued = keysOf(rows, "queued");
	const stale = staleNote(ctx, true);
	const token = tokenRejected();
	const unlinked = keysMissingIssue(rows, ctx.cwd);
	return `[work: ${active(rows)}/${workCap(ctx)}${queued.length ? ` | queued: ${queued.join(", ")}` : ""}${stale ? ` | stale: ${stale}` : ""}${unlinked.length ? ` | no issue: ${unlinked.join(", ")}` : ""}${token ? ` | GitHub token rejected: ${token}` : ""}]`;
}

let expanded = () => false;

function refresh(ctx: Session & Pick<ExtensionContext, "hasUI" | "ui">): void {
	if (!ctx.hasUI) return;
	const rows = sessionWork(ctx);
	const groups = workGroups(rows);
	const { cwd } = ctx;
	const sessionId = ctx.sessionManager.getSessionId();
	const cap = `${active(rows)}/${maxWork(undefined, cwd, sessionId)}`;
	ctx.ui.setWidget(
		WIDGET_KEY,
		groups.length
			? panel((theme) => ({
					title: "Work",
					meta: `${expanded() ? cap : collapsedMeta(rows, cap)}${tokenRejected() ? " | GitHub token rejected" : ""}`,
					rows: !expanded() ? [] : groups.map(([status, keys]) => ({ label: theme.fg(STATUS_COLOR[status], status), text: keys.map((key) => { const row = rows.find((found) => found.key === key)!; return `${key}${linkBadge(row.links, true)}${etaOf(row, rows) && ` ${etaOf(row, rows)}`}`; }) })),
				}))
			: undefined,
	);
	events?.emit(PANEL_SET_EVENT, undefined);
}

const PROCESS_LIST_CHANNEL = "processes:request:list";
const LIVE_PROCESS = new Set(["running", "terminating", "terminate_timeout"]);
let events: ExtensionAPI["events"] | undefined;

/** The live background processes, as fork-like entries whose task is their command. Empty where no process extension answers. */
function liveProcesses(): (Fork & { state: string })[] {
	const list: { name: string; command: string; status: string }[] = [];
	try {
		events?.emit(PROCESS_LIST_CHANNEL, { reply: (result: typeof list) => list.push(...result) });
	} catch {}
	return list.filter(({ status }) => LIVE_PROCESS.has(status)).map(({ name, command }) => ({ name, task: `${name} ${command}`, state: "running" }));
}

/** The asks of this session whose status no longer fits their forks: a doing ask whose forks all finished (or, with `unstaffed`, that has no live fork or process), naming the live forks that staff no ask, and a waiting ask with a fork that finished since it waited. */
function staleAsks(ctx: Session, unstaffed = false): StaleAsk[] {
	const rows = sessionWork(ctx);
	const runs = forkRegistry();
	const processes = liveProcesses(), waiting = runs?.waiting?.() ?? [];
	const live = new Set<Fork>([...(runs?.live() ?? []), ...waiting, ...processes]);
	const unlinked = (runs?.live() ?? []).filter((fork) => !fork.stub && !rows.some((row) => row.status !== "done" && ownForks(row, rows, [fork]).length)).map((fork) => fork.name);
	const loose = unlinked.length ? `, live forks on no open ask: ${unlinked.join(", ")}` : "";
	const pinned = openAsks(branchOf(ctx.sessionManager) as never).length > 0;
	let named = false;
	const stale = rows.flatMap((row) => {
		const own = ownForks(row, rows, [...(runs?.all() ?? []), ...waiting, ...processes]);
		const staffed = own.some((fork) => live.has(fork));
		const reasons = [
			row.status === "doing" && !staffed && (own.length || unstaffed) && !prsUnread(row.links) ? `${own.length ? "its forks finished" : "no live fork or process on it"}${loose}` : undefined,
			row.status === "waiting" && own.some((fork) => !live.has(fork) && (fork.endedAt ?? 0) > row.at) ? "a fork finished since it waited" : undefined,
			linkReason(row, staffed),
			duplicateOf(rows, row),
			idleWaiting(row, own.length > 0),
		].filter((reason): reason is string => !!reason);
		named ||= reasons.some((reason) => reason.includes(loose) && !!loose);
		return reasons.length ? [{ key: row.key, reason: reasons.join(", "), pr: row.type !== "review" && openPrs(row.links).length > 0, waitable: prsWaitable(row.links) || issuesWaitable(row.links), waiting: row.status === "waiting" && row.on === "pr", pinned }] : [];
	});
	return unlinked.length && !named ? [...stale, { key: "loose forks", loose: true, reason: `${unlinked.join(", ")} on no open ask: \`work add\` the goal or end them` }] : stale;
}

const staleNote = (ctx: Session, unstaffed = false) => staleAsks(ctx, unstaffed).map(({ key, reason }) => `${key} (${reason})`).join(", ");
const nextLine = (rows: WorkRow[], ctx: Session) => {
	const next = active(rows) < workCap(ctx) ? keysOf(rows, "queued")[0] : undefined;
	return next ? ` Next queued: ${next}. Start it now.` : "";
};
const etaOf = (row: WorkRow, rows: WorkRow[]) => staffEta(readTable(), row, rows, withMembers(forkRegistry()?.live() ?? []), Date.now());
const trackedLinks = (rows: WorkRow[]) => rows.flatMap((row) => (row.links ?? []).filter((link) => (row.status !== "done" || !link.events) && link.kind !== "link" && !link.events?.includes("merged")));

/** Moves each doing ask whose forks all ended, the last not blocked on the user, and whose PRs are ready to merge to waiting on them, and returns their keys. */
function waitAsks(rows: WorkRow[]): string[] {
	const runs = forkRegistry();
	const lastEnded = (row: WorkRow) => ownForks(row, rows, runs?.all() ?? []).sort((a, b) => (b.endedAt ?? 0) - (a.endedAt ?? 0))[0];
	const ready = rows.filter((row) => row.status === "doing" && prsReady(row.links) && lastEnded(row) && lastEnded(row).state !== "blocked" && !ownForks(row, rows, [...(runs?.live() ?? []), ...(runs?.waiting?.() ?? []), ...liveProcesses()]).length);
	for (const row of ready) Object.assign(row, { status: "waiting", on: "pr", at: Date.now(), closeout: undefined });
	return ready.map((row) => row.key);
}

/** Ends each waiting or doing ask whose tracked links all landed, and returns the line that says so, or "". */
function landAsks(rows: WorkRow[], ctx: Session): string {
	const blocked = (row: WorkRow) => ownForks(row, rows, forkRegistry()?.all() ?? []).some((fork) => fork.state === "blocked");
	const landed = rows.filter((row) => (row.status === "waiting" || row.status === "doing") && linksLanded(row.links) && !blocked(row) && !ownForks(row, rows, [...(forkRegistry()?.live() ?? []), ...(forkRegistry()?.waiting?.() ?? []), ...liveProcesses()]).length);
	for (const row of landed) {
		Object.assign(row, { status: "done", at: Date.now(), closeout: undefined });
		delete row.on;
	}
	return landed.length ? `work: done ${landed.map((row) => row.key).join(", ")}, its PRs merged.${nextLine(rows, ctx)}` : "";
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_CONTEXT_CHILD) return registerForkWork(pi);
	events = pi.events;
	let calls: Promise<unknown> = Promise.resolve();
	/** Runs `call` once every earlier work call has ended, so two calls never save over each other's rows. */
	const oneAtATime = <T>(call: () => Promise<T>) => {
		const run = calls.then(call);
		calls = run.catch(() => undefined);
		return run;
	};
	useLinkSources(pi.events);
	useIssueNotes(pi, sessionWork);
	useOpenLinks(pi, (ctx) => detach(refreshLinks)(ctx, { force: true }));
	expanded = registerWorkCollapse(pi, refresh);
	const dropWatched = useWatched(pi);
	pi.registerMessageRenderer(LINKS_TYPE, (message, options, theme) => new Text(theme.fg("dim", options.expanded ? String(message.content) : String(message.content).split("\n", 1)[0]), 0, 0));
	const tellRejected = useTokenNote(pi, LINKS_TYPE, refresh);
	/** Shows the rejected token and tells the lead once. A read that hit it applies no state, so no link counts a miss. */
	let offered = false, dropped = new Set<string>(); // dropped: the ask keys dropped this session
	/** The sorted stale ask keys last told per call site, so each tells the lead only when its stale set changes. */
	const told = { turn: "", reply: "" };
	const staleLine = (site: keyof typeof told, stale: StaleAsk[]) => {
		const keys = stale.map(({ key }) => key).sort().join(" ");
		const changed = keys !== told[site];
		told[site] = keys;
		return changed && keys ? staleMessage(stale) : "";
	};
	const lastRead = new Map<string, number>();
	let pollTimer: ReturnType<typeof setTimeout> | undefined, polling = false;
	let reading: Promise<void> | undefined;
	let followUp: Promise<void> | undefined;
	let generation = 0;
	let abort = new AbortController();
	let timer: ReturnType<typeof setInterval> | undefined;
	let stream = new AbortController();
	let streamKey = "";
	let unsubscribe: (() => void) | undefined;

	/** Streams the state of this session's tracked GitHub links that have state into `applyRead` (`refreshLinks` reads a link with none), starting the stream again when the set of those links changes. */
	function follow(ctx: ExtensionContext): void {
		const links = trackedLinks(sessionWork(ctx)).filter(streamed);
		const key = [...new Set(links.map((link) => `${link.kind} ${link.ref}`))].sort().join(" ");
		if (key === streamKey) return;
		streamKey = key;
		stream.abort();
		stream = new AbortController();
		if (links.length) streamStates(links, (states, missed) => {
			const known = new Set(trackedLinks(sessionWork(ctx)).filter((link) => link.events).map((link) => `${link.kind} ${link.ref}`));
			applyRead(ctx, new Map([...states].filter(([key]) => known.has(key))), missed);
			follow(ctx);
		}, stream.signal);
	}

	function scheduleReads(ctx: ExtensionContext): void {
		clearTimeout(pollTimer);
		if (polling) pollTimer = scheduleLinkReads(trackedLinks(sessionWork(ctx)), lastRead, detach(() => refreshLinks(ctx)));
	}

	/** Reads links without state and non-streaming links due for a read. A forced read reads links without state, or all links with fresh. */
	function refreshLinks(ctx: ExtensionContext, { force = false, wake = true, fresh = false, of = undefined as Link[] | undefined } = {}): Promise<void> {
		const started = generation;
		if (reading) {
			if (force && of) return reading.then(() => (started === generation ? refreshLinks(ctx, { force, wake, fresh, of }) : undefined));
			if (force)
				followUp ??= reading.then(() => {
					followUp = undefined;
					return started === generation ? refreshLinks(ctx, { force, wake, fresh }) : undefined;
				});
			return followUp ?? reading;
		}
		const now = Date.now();
		const tracked = trackedLinks(sessionWork(ctx)).filter((link) => (!of || of.some((own) => own.kind === link.kind && own.ref === link.ref)) && (!link.events || fresh || (!force && !streamed(link) && now - (lastRead.get(link.kind) ?? 0) >= linkInterval(link))));
		if (!tracked.length) { scheduleReads(ctx); return Promise.resolve(); }
		if (!force) for (const link of tracked) lastRead.set(link.kind, now);
		reading = (async () => {
			const states = await readStates(tracked, abort.signal).catch((error) => { if (!(error instanceof AuthRejected)) throw error; tellRejected(ctx); });
			if (started !== generation || !states) return;
			applyRead(ctx, states, tracked, { force, wake });
			follow(ctx);
		})().finally(() => { reading = undefined; scheduleReads(ctx); });
		return reading;
	}

	/** Applies what a read or the stream showed of the links of `tracked` to this session's asks, and tells the lead as `refreshLinks` says. */
	function applyRead(ctx: ExtensionContext, states: Parameters<typeof applyStates>[1], tracked: Link[], { force = false, wake = true } = {}): void {
		tellRejected(ctx);
		withLockSync(fileOf(ctx.cwd, ctx.sessionManager.getSessionId()), () => applyReadLocked(ctx, states, tracked, { force, wake })); }
	function applyReadLocked(ctx: ExtensionContext, states: Parameters<typeof applyStates>[1], tracked: Link[], { force = false, wake = true } = {}): void {
		const before = new Set(staleAsks(ctx, true).map(({ key, reason }) => `${key} ${reason}`));
		const file = fileOf(ctx.cwd, ctx.sessionManager.getSessionId());
		const rows = readFile(file).rows;
		const pinned = openAsks(branchOf(ctx.sessionManager) as never).flatMap((ask) => (ask.pr ? [ask.pr] : []));
		const claimedBy = (row: WorkRow) => rows.filter((other) => other !== row).flatMap((other) => (other.links ?? []).filter((link) => link.kind === "pr").map((link) => `pr ${link.ref}`.toLowerCase()));
		const applied = rows.map((row) => {
			const { woke, urgent, ...rest } = applyStates(row.links ?? [], states, tracked, pinnedFor(row.links ?? [], pinned), claimedBy(row));
			return { key: row.key, ...rest, ...(row.status === "done" ? { woke: [], urgent: false } : { woke, urgent }) };
		});
		const changed = applied.some((row) => row.changed);
		const missed = force ? rows.flatMap(({ key, links = [] }) => links.filter((link) => !link.events && tracked.some((own) => own.ref === link.ref && own.kind === link.kind)).map((link) => `${key}: could not read ${linkMarkdown(link)}`)) : [];
		const woke = [...dropWatched(applied.flatMap(({ key, woke }) => woke.map((line) => `${key}: ${line}`))), ...missed].join(", ");
		const waited = waitAsks(rows);
		const landed = landAsks(rows, ctx);
		const next = waited.length && !landed ? nextLine(rows, ctx) : "";
		if (!changed && !landed && !waited.length && !missed.length) return;
		writeFile(file, rows);
		refresh(ctx);
		const stale = staleAsks(ctx, true);
		const fresh = wake && staleMessage(stale.filter(({ key, reason }) => !before.has(`${key} ${reason}`)));
		const now = new Set(stale.map(({ key, reason }) => `${key} ${reason}`));
		const cleared = wake && [...before].filter((line) => !now.has(line)).map((line) => line.replace(" ", " (") + ")").join(", ");
		const content = [woke && `work: ${woke}.`, landed, next && `work: ${waited.join(", ")} waits on its PRs.${next}`, fresh, cleared && `work: no longer stale: ${cleared}.`].filter(Boolean).join("\n");
		const wakes = applied.some((row) => row.urgent) || missed.length > 0 || Boolean(fresh) || Boolean(next) || Boolean(landed && nextLine(rows, ctx));
		if (content) sendNote(pi, { customType: LINKS_TYPE, content, display: false }, wakes);
	}

	/** The links of `found` that `row` lacks, without one another ask already holds as merged: a resumed fork can name its earlier task's PR again. */
	const newLinks = (row: WorkRow, rows: WorkRow[], found: Link[]): Link[] =>
		found.filter((link) => !row.unlinked?.includes(link.ref) && !row.links?.some((own) => own.ref === link.ref && own.kind === link.kind) && !rows.some((other) => other !== row && other.links?.some((own) => own.ref === link.ref && own.kind === link.kind && own.events?.includes("merged"))));

	/** Links each GitHub PR and issue in the ref a finished fork's reply names to the ask of this session the fork staffs, and returns whether it linked any. */
	function linkForkRef(ctx: ExtensionContext, run: { work?: string; replyRef?: string; endedAt?: number }): boolean {
		const found = refLinks(run.replyRef);
		if (!run.work || !run.endedAt || !found.length) return false;
		const file = fileOf(ctx.cwd, ctx.sessionManager.getSessionId());
		return withLockSync(file, () => linkForkRefLocked(ctx, run, file, found)); }
	function linkForkRefLocked(ctx: ExtensionContext, run: { work?: string }, file: string, found: Link[]): boolean {
		const rows = readFile(file).rows;
		const row = rows.find((candidate) => candidate.key === run.work);
		if (!row) return false;
		const added: Link[] = [];
		for (const link of newLinks(row, rows, found)) {
			try { claimIssue(file, link, () => { added.push(link); row.links = [...(row.links ?? []), link]; writeFile(file, rows); }); }
			catch (error) { if (!isClaimRefusal(error)) throw error; ctx.ui?.notify?.(`${error.message}. Not linked to ${row.key}`, "warning"); }
		}
		if (!added.length) return false;
		detach(refreshLinks)(ctx, { force: true });
		return true;
	}

	/** Waits and ends the asks a fork's end settles, as the last read of their links shows them. */
	function settleAsks(ctx: ExtensionContext): void {
		const file = fileOf(ctx.cwd, ctx.sessionManager.getSessionId());
		withLockSync(file, () => settleLocked(ctx, file)); }
	function settleLocked(ctx: ExtensionContext, file: string): void {
		const rows = readFile(file).rows;
		const waited = waitAsks(rows).length > 0;
		const landed = landAsks(rows, ctx);
		if (!waited && !landed) return;
		writeFile(file, rows);
		refresh(ctx);
		if (landed) sendNote(pi, { customType: LINKS_TYPE, content: landed, display: false }, Boolean(nextLine(rows, ctx)));
	}

	pi.on("session_start", (_event, ctx) => {
		offered = false;
		Object.assign(told, { turn: "", reply: "" });
		lastRead.clear(); polling = true;
		refresh(ctx);
		follow(ctx);
		scheduleReads(ctx);
		clearInterval(timer);
		timer = setInterval(detach(async () => { if (ctx.hasUI && (await addDiscovered(ctx.cwd, fileOf(ctx.cwd, ctx.sessionManager.getSessionId()), undefined, dropped))) refresh(ctx); await refreshLinks(ctx); }), LINK_REFRESH_MS);
		timer.unref();
		unsubscribe?.();
		unsubscribe = forkRegistry()?.onChange((run) => {
			if (!linkForkRef(ctx, run) && run.endedAt) settleAsks(ctx);
		});
	});

	pi.on("session_shutdown", () => {
		generation++;
		abort.abort();
		abort = new AbortController();
		clearInterval(timer);
		polling = false; clearTimeout(pollTimer);
		streamKey = "";
		stream.abort();
		unsubscribe?.();
	});

	pi.on("before_agent_start", (_event, ctx) => {
		detach(refreshLinks)(ctx);
		follow(ctx);
		const content = [offered ? undefined : pickup(ctx), staleLine("turn", staleAsks(ctx, true))].filter(Boolean).join("\n");
		offered = true;
		if (content) return { message: { customType: PICKUP_TYPE, content, display: false } };
	});

	pi.registerTool({
		name: "work",
		label: "Work",
		description: `Track the user's asks of this session, at most the installed cap (maxWork) in progress. add <key> <text> [task] starts an ask (in a repo that tracks work with issues, pass the issue as ref, or give an investigation, sweep or retrospective type research or chore, or a small fix type fix with its PR or no ref, and for work in another repo pass target as that repo's checkout), or queues it at the cap and returns the line to tell the user. start <key> claims a queued or waiting ask. start, done and drop also act on an ask an ended session left. done <key> ends an ask and names the next queued one, and fails while a linked PR is open. wait <key> [on] marks an ask as blocked on the user while a pinned ask is open (pin it with the asks tool, action add, before calling wait), or with on pr as waiting only on its linked PRs' CI, review or merge once its fork ended and each PR read open or merged, and ends it once its linked PRs merge. A waiting ask shows as approval while a linked PR waits on a review GitHub requires or has the pending:approval label. drop <key> removes it. link <key> <ref> [kind] links an ask to a GitHub PR or issue, whose state it tracks and which must exist, or to any other ticket or URL, and add takes ref too. unlink <key> <ref> removes a link. move <key> [before] puts a queued ask first in the queue, or just before the queued ask named in before. list shows every open ask, and a done ask leaves it by itself.`,
		parameters: Type.Object({
			action: Type.Union([Type.Literal("add"), Type.Literal("start"), Type.Literal("done"), Type.Literal("wait"), Type.Literal("drop"), Type.Literal("move"), Type.Literal("list"), Type.Literal("link"), Type.Literal("unlink")]),
			key: Type.Optional(Type.String({ description: "Short slug, such as fix-login. Required except for list" })),
			text: Type.Optional(Type.String({ description: "What the user asked, for add" })),
			task: Type.Optional(Type.String({ description: "The planned memory task/ name, for add" })),
			before: Type.Optional(Type.String({ description: "The queued ask to move key in front of, for move. Omit to move key first" })),
			on: Type.Optional(Type.Union([Type.Literal("user"), Type.Literal("pr")], { description: "For wait: user (default), or pr when the ask waits only on its PR's CI, review or merge, or on open linked issues" })),
			ref: Type.Optional(Type.String({ description: "For link, unlink and add: a GitHub PR or issue URL, owner/repo#N, or any other ticket or URL. A repo that tracks work with issues needs an issue ref on add, unless the type is research, chore or fix" })),
			type: Type.Optional(Type.Union(WORK_TYPES.map((type) => Type.Literal(type)), { description: "What kind of work the ask is, for add. Names the type its forks are estimated by. Research, chore and fix asks add with no issue" })),
			target: Type.Optional(Type.String({ description: "For add: the directory the ask's work is in, when it is not the session cwd. Its origin remote decides whether the ask needs an issue ref" })),
			kind: Type.Optional(Type.Union([Type.Literal("pr"), Type.Literal("issue")], { description: "For link of owner/repo#N: whether N is a PR or an issue. Read from GitHub when left out" })),
		}),
		async execute(toolCallId, params, _signal, _onUpdate, ctx) {
			return oneAtATime(() => withLock(fileOf(ctx.cwd, ctx.sessionManager.getSessionId()), async () => {
				recordMainTools(ctx, toolCallId);
				const file = fileOf(ctx.cwd, ctx.sessionManager.getSessionId());
				const rows = readFile(file).rows;
				await rankQueue(rows, ctx.cwd);
				const cap = workCap(ctx);
				const reply = (text: string) => {
					refresh(ctx);
					const stale = staleLine("reply", staleAsks(ctx));
					return { content: [{ type: "text" as const, text: stale ? `${text}\n${stale}` : text }], details: {} };
				};
				if (params.action === "list") return reply(rows.filter((row) => row.status !== "done").map((row) => [`${shownStatus(row)} ${row.key}: ${row.text}${etaOf(row, rows) && ` (${etaOf(row, rows)})`}`, ...(row.links ?? []).map((link) => `  ${linkMarkdown(link)}${link.state ? ` ${link.state}` : ""}`)].join("\n")).join("\n") || "no asks");
				const key = params.key ?? "";
				if (!KEY_PATTERN.test(key)) throw new Error(`key must match ${KEY_PATTERN}`);
				let row = rows.find((candidate) => candidate.key === key);
				const save = () => writeFile(file, rows);
				/** Checks a link stored on the ask. Where it does not exist and this call `added` it, removes it from the ask again, adding `kept` to the error. */
				const verify = (link: Link, added: boolean, kept = "") =>
					checkLink(link, ctx.cwd).finally(() => tellRejected(ctx)).catch((error: Error) => {
						if (!added) throw error;
						const stored = readFile(file).rows;
						for (const own of [stored.find((candidate) => candidate.key === key), rows.find((candidate) => candidate.key === key)]) {
							if (own?.links) own.links = own.links.filter((other) => other.ref !== link.ref || other.kind !== link.kind);
							if (own && !own.links?.length) delete own.links;
						}
						writeFile(file, stored);
						refresh(ctx);
						throw new Error(`${error.message}${error instanceof AuthRejected ? ". The link was not saved" : ""}${kept}`);
					});
				if (row?.status === "waiting" && params.action === "add") params = { ...params, action: "start" };
				if (params.action === "add") {
					if (!params.text) throw new Error("add needs text");
					if (row && row.status !== "done") throw new Error(`${key} is already ${row.status}. ${["doing", "closing"].includes(row.status) ? "A follow-up joins it" : `Run \`work start ${key}\` to claim it`}, or add under a new key`);
					const status = active(rows) < cap ? "doing" : "queued";
					const link = await (params.ref ? Promise.resolve(resolveLink(params.ref, params.kind, ctx.cwd)).finally(() => tellRejected(ctx)) : undefined);
					const added: WorkRow = { key, text: params.text, ...(params.task ? { task: params.task } : {}), ...(params.type ? { type: params.type } : {}), ...(params.target ? { target: path.resolve(ctx.cwd, params.target) } : {}), ...(link ? { links: [link, ...await closingIssue(link, ctx.cwd)] } : {}), status, at: Date.now() };
					const missing = missingIssueNote(added, path.resolve(ctx.cwd, params.target ?? ""));
					if (missing) throw new Error(`${missing} Or add it with ref <owner/repo>#<n> and kind issue${added.type === "review" ? ", or type review adds with a PR as ref (<owner/repo>#<n>, kind pr)" : ""}. Or pass \`target\` as the repo checkout the work is in. An ask with no tracker item, such as an investigation, sweep or retrospective, adds with type research or chore, and a small fix adds with type fix.`);
					rows.splice(row ? rows.indexOf(row) : rows.length, row ? 1 : 0, added);
					if (link) claimIssue(file, added.links ?? [], save);
					else save();
					const note = link ? await verify(link, true, `. ${key} was added without the link`) : "";
					if (link) await refreshLinks(ctx, { force: true, wake: false });
					return reply(`${status === "doing" ? `started ${key} (${active(rows)}/${cap})` : capLine(rows, key)}${note}`);
				}
				const source = row || params.action === "wait" || params.action === "move" ? undefined : endedWork(ctx).find((ended) => ended.rows.some((candidate) => candidate.key === key && candidate.status !== "done"));
				if (source) {
					const adopted = source.rows.find((candidate) => candidate.key === key)!;
					const drop = () => writeFile(source.file, source.rows.filter((candidate) => candidate !== adopted), source.pid);
					const status = params.action === "start" && active(rows) < cap ? "doing" : "queued";
					row = { ...adopted, closeout: undefined, status, ...(params.action === "start" ? { at: Date.now() } : {}) };
					rows.push(row);
					if (params.action === "done" || params.action === "drop") {
						save();
						drop();
					}
					else {
						claimIssue(file, adopted.links ?? [], () => {
							save();
							drop();
						});
						if (params.action === "start") return reply(status === "doing" ? `started ${key} (${active(rows)}/${cap})` : capLine(rows, key));
					}
				}
				if (!row) {
					const own = (forkRegistry()?.all() ?? []).find((fork) => fork.name === key && askOf(rows, fork));
					throw new Error(`unknown ask "${key}"${own ? `. ${key} is a fork name, not an ask key. Fork ${key} works ask ${askOf(rows, own)}.` : dropped.has(key) ? `. ${key} was dropped earlier this session. Run \`work add ${key} <text> ref:<ref>\` to track it again` : ""}`);
				}
				if (params.action === "link" || params.action === "unlink") {
					if (!params.ref) throw new Error(`${params.action} needs ref`);
					const resolved = resolveLink(params.ref, params.kind ?? row.links?.find((own) => own.ref === params.ref)?.kind, ctx.cwd);
					const link = await Promise.resolve(resolved).finally(() => tellRejected(ctx));
					const others = (row.links ?? []).filter((own) => own.ref !== link.ref || own.kind !== link.kind);
					const added = others.length === (row.links?.length ?? 0);
					row.links = params.action === "link" ? [...others, row.links?.find((own) => !others.includes(own)) ?? link] : others;
					if (!row.links.length) delete row.links;
					row.unlinked = (row.unlinked ?? []).filter((ref) => ref !== link.ref).concat(params.action === "unlink" ? link.ref : []);
					if (!row.unlinked.length) delete row.unlinked;
					const landed = landAsks(rows, ctx);
					if (params.action === "link") claimIssue(file, link, save);
					else save();
					const note = params.action === "link" ? await verify(link, added) : "";
					if (params.action === "link") await refreshLinks(ctx, { force: true, wake: false });
					return reply(`${params.action === "link" ? "linked" : "unlinked"} ${key} ${params.action === "link" ? "to" : "from"} ${linkMarkdown(link)}${note}${landed && `\n${landed}`}`);
				}
				if (params.action === "move") {
					const queued = (name: string) => {
						const found = rows.find((candidate) => candidate.key === name);
						if (found?.status !== "queued") throw new Error(found ? `${name} is ${found.status}, not queued` : `unknown ask "${name}"`);
						return found;
					};
					if (row.status === "doing") return reply(`${key} is already doing`);
					queued(key);
					if (params.before === key) throw new Error("cannot move an ask before itself");
					const anchor = params.before ? queued(params.before) : rows.find((candidate) => candidate.status === "queued")!;
					row.moved = true;
					if (anchor !== row) {
						rows.splice(rows.indexOf(row), 1);
						rows.splice(rows.indexOf(anchor), 0, row);
					}
					save();
					return reply(`queue: ${keysOf(rows, "queued").join(", ")}`);
				}
				const rewait = params.action === "wait" && row.status === "waiting" && row.on === params.on ? `${key} was already waiting, so no slot was freed. ` : "";
				if (params.action === "wait" && params.on === "pr") {
					const found = ownForks(row, rows, (forkRegistry()?.all() ?? []).filter((fork) => fork.endedAt)).flatMap((fork) => refLinks(fork.replyRef));
					const added = newLinks(row, rows, found);
					for (const link of added) {
						try { claimIssue(file, link, () => { row!.links = [...(row!.links ?? []), link]; save(); }); }
						catch (error) { if (!isClaimRefusal(error)) throw error; ctx.ui?.notify?.(`${error.message}. Not linked to ${key}`, "warning"); }
					}
				}
				if (params.action === "wait" && params.on === "pr" && row.links?.some((link) => !link.events) && (await refreshLinks(ctx, { force: true, wake: false }).then(() => rows.splice(0, rows.length, ...readFile(file).rows)))) row = rows.find((candidate) => candidate.key === key)!;
				if (params.action === "done" && row.type !== "review" && openPrs(row.links).length && (await refreshLinks(ctx, { force: true, wake: false, fresh: true, of: row.links }).then(() => rows.splice(0, rows.length, ...readFile(file).rows)))) row = rows.find((candidate) => candidate.key === key)!;
				const unread = params.action === "wait" && params.on === "pr" ? firstUnread(row.links) : undefined;
				if (unread) throw new Error(`${key}: could not read ${unread.ref} yet, retry \`work wait ${key} on pr\``);
				const keep = "keep the ask doing with a fork on it, or `work drop` it.";
				const refusal = params.action === "wait" && (params.on === "pr" ? !prsWaitable(row.links) && !issuesWaitable(row.links) && `${key} needs linked PRs or other change links that all read open or merged. \`work link ${key} <ref>\`, then \`work wait ${key} on pr\`, or unlink a closed one, first. Where another ask's change carries its fix, \`work drop\` it and give its goal to that ask's fork. Else ${keep}` : !openAsks(branchOf(ctx.sessionManager) as never).length && `${key}: no pinned ask is open. Pin the user's decision with the asks tool (action add) first, then call work wait. Never pin a placeholder ask for a decision the user cannot act on yet. Where the ask waits on another ask's fix, not the user, \`work link ${key} <owner/repo>#<n> pr\`, then \`work wait ${key} on pr\`, or \`work drop\` it and give its goal to that ask's fork. Else ${keep}`);
				if (params.action === "done" && row.type !== "review" && openPrs(row.links).length) throw new Error(`${key} links open PR ${openPrs(row.links).join(", ")}: call work with action=wait, key=${key}, on=pr. The ask ends by itself when the PR merges. Use work drop only to abandon it.`);
				if (refusal) throw new Error(refusal);
				const held = holdsIssues(row);
				if (params.action === "drop" && dropped.add(key)) { rows.splice(rows.indexOf(row), 1); if (row.discovered) dropSkip(ctx.cwd, discoveredRef(row)); }
				else if (params.action === "start") {
					if (row.status === "waiting") { if (!forked(row, rows)) row.closeout = true; }
					else if (row.status !== "doing" && active(rows) >= cap) {
						if (row.status === "queued") {
							const done = staleAsks(ctx).filter((stale) => rows.some((row) => row.key === stale.key && row.status === "doing") && stale.reason.startsWith("its forks finished")).map((stale) => stale.key);
							throw new Error(`at the cap of ${cap}: finish or wait an ask first. Doing: ${counted(rows).join(", ")}${done.length ? `. Doing asks whose forks finished, so \`work wait\` or \`work done\` them: ${done.join(", ")}` : ""}`);
						}
						rows.splice(rows.indexOf(row), 1);
						const first = rows.findIndex((candidate) => candidate.status === "queued");
						rows.splice(first < 0 ? rows.length : first, 0, { ...row, status: "queued", at: Date.now() });
						save();
						return reply(capLine(rows, key));
					}
					row.status = "doing";
				} else {
					row.status = params.action === "done" ? "done" : "waiting";
					if (params.action === "done" || !forked(row, rows)) delete row.closeout;
				}
				if (params.action === "wait" && params.on === "pr") row.on = "pr";
				else delete row.on;
				if (params.action === "wait") for (const link of row.links ?? []) link.seen = link.comments;
				row.at = Date.now();
				const landed = params.action === "wait" ? landAsks(rows, ctx) : "";
				!held && holdsIssues(row) ? claimIssue(file, row.links ?? [], save) : save();
				if (params.action === "start") return reply(`started ${key}${row.closeout ? " to close it out, outside the cap" : ""} (${active(rows)}/${cap})`);
				const left = ["drop", "done"].includes(params.action) ? (forkRegistry()?.live() ?? []).filter((fork) => fork.work === key).map((fork) => fork.name) : [];
				return reply(landed || `${rewait}${params.action === "drop" ? "dropped" : params.action === "done" ? "done" : shownStatus(row) === "approval" ? "waiting on the user's approval:" : row.on ? "waiting on CI, review or merge:" : "waiting on the user:"} ${key}.${left.length ? ` Live forks still on it: ${left.join(", ")}. Move or end them.` : ""}${params.action === "done" ? " Report its outcome to the user in this reply." : ""}${nextLine(rows, ctx)}`);
			}));
		},
	});
}
