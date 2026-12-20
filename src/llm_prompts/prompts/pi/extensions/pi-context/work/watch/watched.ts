// Records the PRs the running `fai-prompts watch gh-pr` calls of the session name, so work's own notes do not repeat what those watches report.

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const WATCH_PR = /\b(?:fai|llm)-prompts watch gh-pr\b/;

const VALUE_OPTIONS = new Set(["--until", "--repo", "--author", "--head", "--since", "--interval", "--timeout"]);
const MERGED = /\bmerged$/;
const CLOSED = /\bclosed$/;
const CI_FAILED = /\bfailed CI$/;
const CI_CANCELLED = /\bhad CI cancelled$/;
const CI_APPROVAL = /\bwaits on CI approval$/;
const READY = /\bis ready for review$/;
const BLOCKED = /\bis blocked$/;
const CONFLICTS = /\bhas a merge conflict\b/;
const DEQUEUED = /\bleft the merge queue\b/;
const QUEUE_FAILED = /\bfailed its merge-queue checks\b/;
const IDLE = /\bhas made no progress\b/;
const COMMENTS = /\bhas new comments$/;
const REVIEWS = [/\bhas unresolved review findings\b/];

/** The Work notes each `--until` value of `watch gh-pr` reports, by the events of `WAKE_TEXT` in `work/links.ts`. A value not listed (such as `ci=pass`) covers none. */
const UNTIL_NOTES: Record<string, RegExp[]> = {
	merged: [MERGED],
	"merged=true": [MERGED],
	"state=closed": [CLOSED],
	ci: [CI_FAILED, CI_CANCELLED, CI_APPROVAL],
	"ci=fail": [CI_FAILED],
	"ci=failure": [CI_FAILED],
	"ci=cancelled": [CI_CANCELLED],
	"ci=approval": [CI_APPROVAL],
	approval: [CI_APPROVAL],
	ready: [READY],
	"ready=true": [READY],
	blocked: [BLOCKED],
	"blocked=true": [BLOCKED],
	conflicts: [CONFLICTS],
	"conflicts=true": [CONFLICTS],
	dequeued: [DEQUEUED],
	"dequeued=true": [DEQUEUED],
	queue_failed: [QUEUE_FAILED],
	"queue_failed=true": [QUEUE_FAILED],
	idle: [IDLE],
	"idle=true": [IDLE],
	update: REVIEWS,
	"changed:reviews": REVIEWS,
	comments: [COMMENTS],
	"changed:comments": [COMMENTS],
};
/** What a watch with no `--until` reports: its terminal events. */
const DEFAULT_NOTES = [MERGED, CLOSED];

type Args = { repos: string[]; untils: string[]; bare: string[]; targets: string[] };

/** The options and targets of the `watch gh-pr` call that starts at the start of `tokens`. */
function parseArgs(tokens: string[]): Args {
	const args: Args = { repos: [], untils: [], bare: [], targets: [] };
	const values: Record<string, string[]> = { "--repo": args.repos, "--until": args.untils };
	for (let i = 0; i < tokens.length; i++) {
		const [name, inline] = tokens[i].split(/=(.*)/s);
		if (VALUE_OPTIONS.has(name)) values[name]?.push(inline ?? tokens[i + 1] ?? "");
		if (VALUE_OPTIONS.has(name) && inline === undefined) i++;
		else if (!name.startsWith("-")) (/^\d+$/.test(name) ? args.bare : args.targets).push(name);
	}
	return args;
}

/** The PRs (`owner/repo#N`, lowercase) the `watch gh-pr` calls among `commands` name, each with the Work notes its watches report (by their `--until`). A bare number takes the call's only `--repo`. */
export function watchedPrs(commands: Iterable<string>): Map<string, RegExp[]> {
	const prs = new Map<string, RegExp[]>();
	for (const command of commands) {
		const at = command.search(WATCH_PR);
		if (at < 0) continue;
		const { repos, untils, bare, targets } = parseArgs(command.slice(at).split(/\s+/).slice(3));
		const notes = untils.length ? untils.flatMap((until) => UNTIL_NOTES[until.toLowerCase()] ?? []) : DEFAULT_NOTES;
		const named = targets.flatMap((target) => [...target.matchAll(/([\w.-]+\/[\w.-]+)(?:#|\/pull\/)(\d+)/g)].map(([, repo, number]) => `${repo}#${number}`));
		const given = repos.length === 1 ? bare.map((number) => `${repos[0]}#${number}`) : [];
		for (const pr of [...named, ...given].map((ref) => ref.toLowerCase())) prs.set(pr, [...(prs.get(pr) ?? []), ...notes]);
	}
	return prs;
}

const mentions = (line: string, pr: string) => new RegExp(`(?<![\\w.-])${pr.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?!\\d)`).test(line.toLowerCase());

/** The `lines` except each note about a PR that one of its watches reports. */
export const dropWatched = (prs: Map<string, RegExp[]>, lines: string[]): string[] => lines.filter((line) => ![...prs].some(([pr, notes]) => mentions(line, pr) && notes.some((note) => note.test(line))));

/** Tracks the session's running watches (foreground bash calls and `process` starts, until they end), and returns a function that drops the lines about the PRs they name. */
export function useWatched(pi: ExtensionAPI): (lines: string[]) => string[] {
	const running = new Map<string, string>(); // call or process id -> command
	pi.on("tool_call", (event) => {
		const { command } = event.input as { command?: string };
		if (event.toolName === "bash" && command) running.set(event.toolCallId, command);
	});
	pi.on("tool_result", (event) => void running.delete(event.toolCallId));
	pi.events.on("processes:started", (info) => void running.set((info as { id: string }).id, (info as { command: string }).command));
	pi.events.on("processes:ended", (info) => void running.delete((info as { id: string }).id));
	return (lines) => dropWatched(watchedPrs(running.values()), lines);
}
