import { execFileSync } from "node:child_process";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { isOwnRepo } from "../../core/repos/own-repos.js";
import { installedValue } from "../installed.ts";
import type { WorkRow } from "./store.ts";

const GITHUB_REMOTE = /^(?:[\w+]+:\/\/)?(?:[^@/]+@)?github\.com(?::\d+)?[:/]([\w.-]+\/[\w.-]+?)(?:\.git)?\/?$/;
const SLUG_REF = /^([\w.-]+\/[\w.-]+)#\d+$/;

/** The `owner/repo` of the GitHub `origin` remote of `cwd`, or undefined. */
export function originRepo(cwd: string): string | undefined {
	try {
		return GITHUB_REMOTE.exec(execFileSync("git", ["remote", "get-url", "origin"], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim())?.[1];
	} catch {
		return undefined;
	}
}

const REMOTE = /^(?:[\w+]+:\/\/)?(?:[^@/]+@)?([^:/]+)(?::\d+)?[:/](.+?)(?:\.git)?\/?$/;

/** The `host/path` of the `origin` remote of `cwd` on any git host, or undefined. */
export function originPath(cwd: string): string | undefined {
	try {
		const match = REMOTE.exec(execFileSync("git", ["remote", "get-url", "origin"], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim());
		return match ? `${match[1]}/${match[2]}` : undefined;
	} catch {
		return undefined;
	}
}

/** The repos an ask's work is in: those of its linked GitHub PRs and issues, else the `origin` remote of its target directory, else of `cwd`. */
const askRepos = (row: WorkRow, cwd: string): string[] => {
	const linked = (row.links ?? []).flatMap((link) => (link.kind === "link" ? [] : (SLUG_REF.exec(link.ref)?.[1] ?? [])));
	const origin = originRepo(row.target ?? cwd);
	return linked.length ? [...new Set(linked)] : origin ? [origin] : [];
};

/** Types of ask that add with no issue: an investigation, sweep or retrospective, and a small fix that goes straight to a PR. */
const NO_ISSUE_TYPES = new Set(["research", "chore", "fix"]);

/** The note naming the `work link` fix where an ask's work is in a repo of the installed `ownRepos` and it has no linked issue, else "". */
export function missingIssueNote(row: WorkRow, cwd: string): string {
	const tracked = installedValue("ownRepos");
	if (!Array.isArray(tracked) || (row.type !== undefined && NO_ISSUE_TYPES.has(row.type)) || row.links?.some((link) => link.kind === "issue" || link.kind === "link" || (row.type === "review" && link.kind === "pr"))) return "";
	const repo = askRepos(row, cwd).find((slug) => isOwnRepo(slug, tracked.map(String)));
	return repo ? `${row.key} has no linked issue, but its work is in ${repo}, which tracks work with issues. File or find one, then \`work link ${row.key} ${repo}#<n> issue\`.` : "";
}

/** The keys of the open asks of `rows` that `missingIssueNote` flags. */
export const keysMissingIssue = (rows: WorkRow[], cwd: string): string[] => rows.filter((row) => row.status !== "done" && missingIssueNote(row, cwd)).map((row) => row.key);

/** The ask key a fork, fork_resume or `work start` call names, else undefined. */
const calledKey = (event: { toolName: string; input: unknown }): string | undefined => {
	const input = event.input as { work?: string; action?: string; key?: string };
	return event.toolName === "work" ? (input.action === "start" ? input.key : undefined) : ["fork", "fork_resume"].includes(event.toolName) ? input.work : undefined;
};

/** Refuses a fork, fork_resume or `work start` on an ask in a tracked repo with no linked issue, naming the `work link` fix. Work outside a tracked repo, such as user config, proceeds. */
export function useIssueNotes(pi: ExtensionAPI, sessionWork: (ctx: ExtensionContext) => WorkRow[]): void {
	pi.on("tool_call", (event, ctx) => {
		const key = calledKey(event);
		const row = key ? sessionWork(ctx).find((candidate) => candidate.key === key) : undefined;
		const note = row && missingIssueNote(row, path.resolve(ctx.cwd, (event.input as { target?: string }).target ?? row.target ?? ""));
		if (note) return { block: true, reason: `Refused: ${note}` };
	});
}
