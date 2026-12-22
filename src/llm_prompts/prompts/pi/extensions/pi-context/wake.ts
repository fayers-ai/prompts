// Decides which fork runs wake the main session, and builds their digest lines.
import { randomUUID } from "node:crypto";
import type { ExtensionAPI, ThemeColor } from "@earendil-works/pi-coding-agent";
import { sendOrHold } from "./pause/index.ts";
import { MAX_BODY_CHARS, OUTCOME_CODES, projectReply } from "./outcome.ts";
import { forkRegistry, type Run } from "./registry.ts";
import { replyText, type Reply } from "./reply.ts";
import { refLinks } from "./work/links.ts";
import { autoResume, withResumeHint, type AutoResume } from "./work/resume-hint.ts";

export type WakeReason = "blocked-on-user" | "failed" | "notify" | "invalid" | "error" | "lost" | "finished";

/** Why main must run now for this run, or undefined while it is live or was cancelled. */
export function wakeReason(run: Run): WakeReason | undefined {
	if (run.state === "cancelled" || run.state === "running" || run.state === "landing") return undefined;
	if (run.state === "lost") return "lost";
	if (run.state === "blocked") return "blocked-on-user";
	if (run.state === "failed") return run.outcome === "failed" ? "failed" : "error";
	if (!run.outcome || !OUTCOME_CODES.includes(run.outcome)) return "invalid";
	if (run.notify) return "notify";
	return "finished";
}

const ASK_START = '(ASK:|DENIED: ")';
const NEVER_CUT = new RegExp(`^${ASK_START}`);
const ASK_LINE = new RegExp(`(^|\\] )${ASK_START}`);

/** The ASK and DENIED lines of a digest or reply text. */
export const askLines = (text: string): string[] => text.split("\n").filter((line) => ASK_LINE.test(line));

/** Whether the user sees a run's digest line: it failed, is blocked on the user, was lost, or carries an ASK or DENIED line. */
export const showsUser = (run: Run): boolean => ["blocked", "failed", "lost"].includes(run.state) || askLines(run.unread ?? "").length > 0;

/** Whether a run's reply ref names a GitHub PR, which the `work` tool links to the ask the run staffs. */
const linksPr = (run: Run) => Boolean(run.work) && refLinks(run.replyRef).some((link) => link.kind === "pr");

/** Whether the digest of `runs` needs the lead to act: a run that did not end plainly done or found-it, has an ASK or DENIED line, or does not link a PR to the ask it staffs. */
export const needsLead = (runs: Run[]): boolean => runs.some((run) => wakeReason(run) !== "finished" || askLines(run.unread ?? "").length > 0 || !linksPr(run));

type Note = { customType: string; content: string; display: boolean; details?: object };

/** Resumes a fork for a flagged work ask, set by the fork extension. Without one, a flag goes to main as before. */
let resumer: ((resume: AutoResume) => Promise<unknown>) | undefined;
export const setFlagResumer = (resume: typeof resumer) => { resumer = resume; };
const resumedAt = new Map<string, number[]>();

/** Steers a background note into main's session with `wakes` in its details (a `work-links` note shows in chat exactly when it wakes): one that wakes starts a turn on an idle lead, any other waits for its next turn. A `work-links` flag on an ask one fork staffs resumes that fork instead, up to twice an hour per ask, and then does not wake main. */
export const sendNote = (pi: Pick<ExtensionAPI, "sendMessage">, note: Note, wakes: boolean) => {
	let { content } = note;
	if (note.customType === "work-links") {
		const runs = forkRegistry()?.all() ?? [];
		if (resumer) {
			const plan = autoResume(content, runs, resumedAt, Date.now());
			for (const resume of plan.resumes) void resumer(resume).catch(() => undefined);
			content = plan.content;
			wakes = wakes && plan.wakes;
		} else content = withResumeHint(content, runs);
	}
	const display = note.customType === "work-links" ? wakes : note.display;
	sendOrHold(pi, { ...note, content, display, details: { ...note.details, wakes } }, wakes ? { deliverAs: "steer", triggerTurn: true } : { deliverAs: "steer" });
};

/** The lines of a reply main may keep, each marked whole when it is never cut: a reply call's verdict, findings, asks and denials, then its report quoted, or a text reply's ASK and DENIED lines. */
function digestParts(reply: string | Reply): { lines: { line: string; whole: boolean }[]; cut: boolean } {
	if (typeof reply !== "string") {
		const fields = replyText({ ...reply, text: undefined }).split("\n").slice(1).map((line) => ({ line, whole: true }));
		const body = (reply.text ?? "").split("\n").filter((line) => line.trim()).map((line) => ({ line: `> ${line}`, whole: false }));
		return { lines: [...fields, ...body], cut: false };
	}
	const projected = projectReply(reply);
	const lines = projected.text.split("\n").filter((line) => !line.startsWith("OUTCOME ")).map((line) => ({ line, whole: NEVER_CUT.test(line) }));
	return { lines, cut: projected.cut };
}

/** The forks a digest message reports, with the work ask each staffs, and its running and queued counts, which its renderer shows collapsed. */
export type DigestDetails = { forks: Pick<Run, "name" | "outcome" | "state" | "ref" | "work" | "replyRef">[]; footer?: string; wakes?: boolean };

type Paint = (color: ThemeColor, text: string) => string;

const plain: Paint = (_color, text) => text;

const CODE_COLORS: Record<string, ThemeColor> = { done: "success", "found-it": "accent", "blocked-on-user": "warning", blocked: "warning", failed: "error", lost: "error" };

const paintCode = (fg: Paint, code: string) => fg(CODE_COLORS[code] ?? "muted", code);

/** `[fork NAME CODE]`, the start of each digest entry. */
const entryHeader = (run: DigestDetails["forks"][number], fg = plain) =>
	`${fg("customMessageText", `[fork ${run.name} `)}${paintCode(fg, run.outcome ?? run.state)}${fg("customMessageText", "]")}`;

/** A header line per fork that is not done, then the given ASK and DENIED lines indented without their fork header, then one line naming the done forks and the footer, each outcome coloured by kind and the footer dimmed. Refs stay out: main reads them in the message content. */
export function collapseDigest({ forks, footer }: DigestDetails, fg = plain, asks: string[] = []): string {
	const done = forks.filter((run) => run.outcome === "done").map((run) => run.name);
	const doneText = done.length ? `${fg("customMessageText", `${done.join(", ")} `)}${paintCode(fg, "done")}` : "";
	const last = doneText && footer ? `${doneText}${fg("dim", ` \u00b7 ${footer}`)}` : doneText || (footer && fg("dim", footer));
	const askText = asks.map((ask) => fg("customMessageText", `  ${ask.replace(/^\[fork [^\]]*\] /, "")}`));
	return [...forks.filter((run) => run.outcome !== "done").map((run) => entryHeader(run, fg)), ...askText, last].filter(Boolean).join("\n");
}

/** The PR numbers a text names as `PR #N`, `/pull/N` or `owner/repo#N`. shortcut: numbers only, so PRs of two repos with one number match, upgrade when that misnames a writer. */
const prNumbers = (text = ""): string[] => [...new Set(Array.from(text.matchAll(/(?:\bPR #|\/pull\/|[\w.-]+\/[\w.-]+#)(\d+)/g), (match) => match[1]))];

const replyString = (reply: string | Reply) => (typeof reply === "string" ? reply : replyText(reply));

/** The `ref` a reply names, from its `OUTCOME` line or its `reply` call. */
export const replyRef = (reply: string | Reply) => (typeof reply === "string" ? /^OUTCOME .*?\bref:(.*)$/m.exec(reply)?.[1] : reply.ref);

/** The PR numbers a writer's reply refs named so far, with this reply's. */
export const writerPrs = (run: Run, reply: string | Reply): string[] | undefined => (run.role === "writer" ? [...new Set([...(run.prs ?? []), ...prNumbers(replyRef(reply))])] : run.prs);

/** `[writer: NAME]` for the latest other writer whose reply refs named a PR that a non-writer's task names, or its reply when the task names none, else undefined. */
export function writerNote(run: Run, reply: string | Reply, runs: Run[]): string | undefined {
	if (run.role === "writer") return undefined;
	const taskPrs = prNumbers(run.task);
	const prs = taskPrs.length ? taskPrs : prNumbers(replyString(reply));
	const writer = runs.filter((other) => other.role === "writer" && other.id !== run.id && other.prs?.some((pr) => prs.includes(pr))).at(-1);
	return writer && `[writer: ${writer.name}]`;
}

/** One digest entry: the run, its code, the lines of its reply main keeps, a note and its ref. */
export function digestLine(run: Run, reply: string | Reply, note?: string): string {
	let room = MAX_BODY_CHARS;
	const parts = digestParts(reply);
	let cut = parts.cut;
	const kept: string[] = [];
	for (const { line, whole } of parts.lines) {
		if (whole) {
			kept.push(line);
			continue;
		}
		cut ||= line.length > room;
		if (room > 0) kept.push(line.slice(0, room));
		room -= line.length + 1;
	}
	if (cut) kept.push(`\u2026 (cut${run.ref ? `, result_fetch ${run.ref}` : ""})`);
	return [entryHeader(run), kept.join("\n"), note, run.ref && `ref ${run.ref}`].filter(Boolean).join(" ");
}

/** How many of a digest's newest entries it shows, and the most characters they take. */
export const DIGEST_ENTRIES_SHOWN = 20;
export const DIGEST_CHARS_SHOWN = 20_000;

/** The most characters a blocked fork's first, ASK and DENIED lines take when its entry is not shown. */
export const ASKS_CHARS_SHOWN = DIGEST_CHARS_SHOWN / DIGEST_ENTRIES_SHOWN;

/** The first, ASK and DENIED lines of each blocked run among the `hidden` entries while they fit DIGEST_CHARS_SHOWN, each over ASKS_CHARS_SHOWN clipped and ended with `clipped`, and the names of the blocked runs clipped or not fitting. */
function blockedAsks(runs: Run[], hidden: string[], clipped: string): { asks: string[]; unshown: string[] } {
	const asks: string[] = [], unshown: string[] = [];
	for (let room = DIGEST_CHARS_SHOWN, index = 0; index < hidden.length; index++) {
		if (runs[index].state !== "blocked") continue;
		const [first, ...rest] = hidden[index].split("\n");
		const full = [first, ...rest.filter((line) => NEVER_CUT.test(line))].join("\n");
		const text = full.length > ASKS_CHARS_SHOWN ? `${full.slice(0, ASKS_CHARS_SHOWN - clipped.length - 1)}\n${clipped}` : full;
		if (text !== full || text.length > room) unshown.push(runs[index].name);
		if (text.length > room) continue;
		asks.push(text);
		room -= text.length;
	}
	return { asks, unshown };
}

/** The digest lines of `runs`, each entry from `textOf`: the newest entries that fit the shown limits, or a preview of the newest one when it alone does not fit. Before them come a line naming the ref `keep` stores the rest in full under, the first, ASK and DENIED lines of each blocked fork not shown while they fit, clipped and marked when over ASKS_CHARS_SHOWN, and a line naming the blocked forks clipped or not fitting. `received` holds the runs main gets in full or by ref. */
export function capDigest(runs: Run[], textOf: (run: Run) => string, keep: (ref: string, text: string) => void): { lines: string[]; received: Run[] } {
	const entries = runs.map(textOf);
	let start = entries.length;
	for (let chars = 0; start && entries.length - start < DIGEST_ENTRIES_SHOWN && chars + entries[start - 1].length <= DIGEST_CHARS_SHOWN; ) chars += entries[--start].length;
	if (!start) return { lines: entries, received: runs };
	const preview = start === entries.length;
	const shown = preview ? [`${entries[start - 1].slice(0, DIGEST_CHARS_SHOWN)}\u2026`] : entries.slice(start);
	const hidden = preview ? entries : entries.slice(0, start);
	const label = `${hidden.length} ${preview ? "fork results in full" : "older fork results"}`;
	const ref = `rc-digest-${randomUUID()}`;
	let stored = true;
	try {
		keep(ref, hidden.join("\n"));
	} catch {
		stored = false;
	}
	const { asks, unshown } = blockedAsks(runs, hidden, `[clipped${stored ? `, full: result_fetch ${ref}` : ""}]`);
	const rest = [...asks, ...(unshown.length ? [`[blocked forks whose asks are not shown in full: ${unshown.join(", ")}]`] : []), ...shown];
	if (!stored) return { lines: [`[${label} not shown]`, ...rest], received: preview ? [] : runs.slice(start) };
	return { lines: [`[${label}: result_fetch ${ref}]`, ...rest], received: runs };
}

/** The lines of `unread` after the `sent` lines it starts with, or all of `unread` when it does not start with them. */
export const afterSent = (unread: string, sent: string | undefined): string => (sent && unread === sent ? "" : sent && unread.startsWith(`${sent}\n`) ? unread.slice(sent.length + 1) : unread);
