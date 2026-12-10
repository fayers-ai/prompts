import { execFileSync } from "node:child_process";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { installedValue } from "../installed.ts";
import type { WorkRow } from "./store.ts";

const GITHUB_REMOTE = /^(?:[\w+]+:\/\/)?(?:[^@/]+@)?github\.com(?::\d+)?[:/]([\w.-]+\/[\w.-]+?)(?:\.git)?\/?$/;
const SLUG_REF = /^([\w.-]+\/[\w.-]+)#\d+$/;

/** The `owner/repo` of the GitHub `origin` remote of `cwd`, or undefined. */
function originRepo(cwd: string): string | undefined {
	try {
		return GITHUB_REMOTE.exec(execFileSync("git", ["remote", "get-url", "origin"], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim())?.[1];
	} catch {
		return undefined;
	}
}

/** The repos an ask's work is in: those of its linked GitHub PRs and issues, else the `origin` remote of `cwd`. */
const askRepos = (row: WorkRow, cwd: string): string[] => {
	const linked = (row.links ?? []).flatMap((link) => (link.kind === "link" ? [] : (SLUG_REF.exec(link.ref)?.[1] ?? [])));
	const origin = originRepo(cwd);
	return linked.length ? [...new Set(linked)] : origin ? [origin] : [];
};

/** The note naming the `work link` fix where an ask's work is in a repo of the installed `issueRepos` and it has no linked issue, else "". */
export function missingIssueNote(row: WorkRow, cwd: string): string {
	const tracked = installedValue("issueRepos");
	if (!Array.isArray(tracked) || row.links?.some((link) => link.kind === "issue")) return "";
	const repo = askRepos(row, cwd).find((slug) => tracked.some((name) => String(name).toLowerCase() === slug.toLowerCase()));
	return repo ? `${row.key} has no linked issue, but its work is in ${repo}, which tracks work with issues. File or find one, then \`work link ${row.key} ${repo}#<n> issue\`.` : "";
}

/** The keys of the open asks of `rows` that `missingIssueNote` flags. */
export const keysMissingIssue = (rows: WorkRow[], cwd: string): string[] => rows.filter((row) => row.status !== "done" && missingIssueNote(row, cwd)).map((row) => row.key);

/** Appends `missingIssueNote` to a successful fork or fork_resume result with a `work` key, and to `work start`. */
export function useIssueNotes(pi: ExtensionAPI, sessionWork: (ctx: ExtensionContext) => WorkRow[]): void {
	pi.on("tool_result", (event, ctx) => {
		const input = event.input as { work?: string; action?: string; key?: string; target?: string };
		const key = event.toolName === "work" ? (input.action === "start" ? input.key : undefined) : ["fork", "fork_resume"].includes(event.toolName) ? input.work : undefined;
		const row = key && !event.isError ? sessionWork(ctx).find((candidate) => candidate.key === key) : undefined;
		const note = row?.status === "doing" && missingIssueNote(row, path.resolve(ctx.cwd, input.target ?? ""));
		if (note) return { content: [...event.content, { type: "text" as const, text: note }], structuredContent: event.structuredContent };
	});
}
