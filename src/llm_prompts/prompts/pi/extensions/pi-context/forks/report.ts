import fs from "node:fs";
import type { AgentToolResult, ExtensionContext, SessionEntry } from "@earendil-works/pi-coding-agent";
import { errorMessage } from "../../core/value/index.js";
import { parseOutcome, projectResult } from "../outcome.ts";
import { replyText } from "../reply.ts";
import { type Event, type Landing, PUSH_REMOTE, type Worktree } from "../merge.ts";
import { type Run, type RunState, sessionFileOf } from "../registry.ts";
import type { Turn, Usage } from "../runner.ts";
import { inPlaceNote } from "./dir/in-place.ts";
import { checkoutNotes } from "./dir/notes.ts";

export const readText = (file: string) => {
	try {
		return fs.readFileSync(file, "utf8");
	} catch {
		return undefined;
	}
};

const BRIEF_CHARS = 40;

/** A landing's escalation reason in a few whole words without paths, such as `fork switched branch`. */
export const briefReason = (reason = ""): string => {
	if (/^the worktree left \S+ for /.test(reason)) return "fork switched branch";
	const words = reason.split(/[:;]/)[0].split(/\s+/).filter((word) => word && !word.includes("/"));
	let text = "";
	for (const word of words) {
		if (`${text} ${word}`.trim().length > BRIEF_CHARS) break;
		text = `${text} ${word}`.trim();
	}
	return text;
};

/** A landing as one short phrase, or with the worktree path and the full reason when `full`. */
export function describeLanding(landing: Landing, tree: Worktree, full = false): string {
	if (landing.state === "escalated") {
		if (landing.removed) return full ? `escalated: ${landing.reason}\nworktree removed: clean` : "worktree removed: clean";
		if (!full) return `kept worktree: ${briefReason(landing.reason)}`;
		const unpushed = landing.unpushed?.count ? `\nbranch ${tree.branch}: ${landing.unpushed.count} commit${landing.unpushed.count === 1 ? "" : "s"} not on ${landing.unpushed.upstream} or any ${PUSH_REMOTE} branch: not pushed` : "";
		return `escalated: ${landing.reason}\nworktree kept at ${tree.path} on branch ${tree.branch}${unpushed}`;
	}
	return [landing.sha ? `landed ${landing.sha.slice(0, 9)}` : "nothing to land", landing.note].filter(Boolean).join("; ");
}

/** The warnings after a writer's landing line: the contribute copies its worktree holds, and a primary checkout that is behind its remote. */
const warnings = (tree: Worktree) => `${tree.held ? ` Warning: your worktree holds the contribute copies of other PRs on ${tree.base}, because ${tree.held}. Keep them out of any PR you open.` : ""}${tree.behind ? ` Warning: ${tree.behind}` : ""}`;

/** Tells a team how to give a writer member its branch. */
const TEAM_BRANCH_NOTE = " A writer member gets its own branch fork/<name> unless you pass branch, and cannot push your branch, so fork it with branch set. For another repo, pass target, branch and base, never a clone inside your worktree.";

/** Tells a writer where its commits land, that it must not name its own checkout or other worktrees, and which files its `task` names are near the file-length limit, or that it writes in place in `dir`, a linked worktree or a directory that is not a git checkout. Empty for a reader. */
export const worktreeLine = (tree?: Worktree, dir?: string, task = "", team = false) =>
	tree ? `Your worktree: ${tree.path}. ${tree.own ? `Your branch is ${tree.branch}, from ${tree.base.startsWith(`${PUSH_REMOTE}/`) ? "" : "the local branch "}${tree.base}. Push it to ${PUSH_REMOTE}: in a contribute repo, open the PR with \`fai-prompts contribute open\`.${team ? TEAM_BRANCH_NOTE : ""}${tree.backup ? ` The old local ${tree.branch} held commits ${tree.base} lacks, so it is kept as ${tree.backup}: report that name.` : ""}` : `Your commits land on ${tree.branch} in ${tree.repo} when you finish.${warnings(tree)}`} Do not name ${tree.repo} or other worktrees in commands.\n${checkoutNotes(tree, task)}` : dir ? inPlaceNote(dir) : "";

/** A note for the lead when a fork that waited for another fork's first request still wrote its prefix instead of reading it: `first` is its first request, `waited` whether it held for a fork with the same prefix, `missTokens` the write size that counts. A fork that was first with its prefix has no note. */
export const firstMissNote = (first: Usage | undefined, waited: boolean, missTokens: number): string | undefined =>
	waited && first && first.cacheRead === 0 && first.cacheWrite >= missTokens ? `[cache] miss: ${Math.round(first.cacheWrite / 1000)}k tokens written by the fork's first request. It waited for another fork with the same prefix to write it, but read none. The shared cache entry was missed.` : undefined;

/** The delegate's reply: its reply call's arguments in the OUTCOME format, or else its last text. */
export const replyOf = (turn: Turn): string => (turn.reply ? replyText(turn.reply) : turn.text);

/** The code and notify flag of the delegate's reply call, or else of its OUTCOME line. */
const outcomeOf = (turn: Turn): { code: string; notify: boolean } | undefined => (turn.reply ? { code: turn.reply.outcome, notify: Boolean(turn.reply.notify) } : parseOutcome(turn.text));

/** What a delegate's reply says about its work: done, or an outcome that stops the landing. A reply without a reply call or a valid OUTCOME line counts as failed. */
export function replyEvent(turn: Turn): Extract<Event, { type: "fork-done" | "fork-failed" | "fork-blocked" }> {
	const reason = turn.error ?? projectResult(replyOf(turn));
	const code = outcomeOf(turn)?.code;
	if (turn.error || code === "failed") return { type: "fork-failed", reason };
	if (code === "blocked-on-user") return { type: "fork-blocked", reason };
	return code === "done" || code === "found-it" ? { type: "fork-done" } : { type: "fork-failed", reason: `the reply has no valid OUTCOME line\n${reason}` };
}

function finalState(code: string | undefined, landing: Landing | undefined): RunState {
	if (code === "failed") return "failed";
	if (code === "blocked-on-user" || landing?.state === "escalated") return "blocked";
	return code === "found-it" || code === "done" ? code : "failed";
}

/** The run fields a finished delegate's reply decides. */
export function endOf(ref: string, turn: Turn, landing: Landing | undefined): Pick<Run, "state" | "outcome" | "notify" | "ref"> {
	const parsed = outcomeOf(turn);
	if (turn.error) return { state: "failed", ref };
	return { state: finalState(parsed?.code, landing), outcome: parsed?.code, notify: parsed?.notify, ref };
}

export function report(ctx: ExtensionContext, error: unknown) {
	const message = `fork: ${errorMessage(error)}`;
	try {
		if (ctx.hasUI) ctx.ui.notify(message, "error");
		else process.stderr.write(`${message}\n`);
	} catch {
		process.stderr.write(`${message}\n`);
	}
}

export const sessionEntriesOf = (files: string, cold: boolean) => (readText(sessionFileOf(files, cold) ?? "") ?? "").split("\n").filter(Boolean).slice(1).map((line) => JSON.parse(line) as SessionEntry);

export const textOf = (result: AgentToolResult<unknown>) => result.content.map((block) => (block.type === "text" ? block.text : "")).join("\n");
