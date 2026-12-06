import { execFile } from "node:child_process";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

/** How often the state of linked PRs and issues is read again at most. */
export const LINK_REFRESH_MS = 300_000;
const WATCH_TIMEOUT_MS = 120_000;
const WATCH_TIMEOUT_EXIT = 124;
const WATCH_MAX_BUFFER_BYTES = 4 * 1024 * 1024;
const GITHUB_URL = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/(pull|issues)\/(\d+)\b/;
const SHORT_REF = /^([\w.-]+\/[\w.-]+)#(\d+)$/;
const GITHUB_URLS = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(?:pull|issues)\/\d+/g;

/** A link of an ask: a GitHub PR or issue as `owner/repo#N`, or any other text (a ticket, CR or URL), which is shown but never read. */
export type Link = { ref: string; kind: "pr" | "issue" | "link"; state?: string; comments?: string; seen?: string };
type Fields = Record<string, string>;
const WATCHED = { pr: { source: "gh-pr", until: "merged" }, issue: { source: "gh-issue", until: "closed" } } as const;

export function parseLink(ref: string, kind?: "pr" | "issue"): Link {
	const url = GITHUB_URL.exec(ref);
	if (url) return { ref: `${url[1]}#${url[3]}`, kind: url[2] === "pull" ? "pr" : "issue" };
	if (SHORT_REF.test(ref)) {
		if (!kind) throw new Error(`say kind pr or issue for ${ref}`);
		return { ref, kind };
	}
	return { ref, kind: "link" };
}

/** The GitHub PR and issue URLs in a fork's ref. */
export const refLinks = (ref = ""): Link[] => [...new Set(ref.match(GITHUB_URLS) ?? [])].map((url) => parseLink(url));

const PR_STATES: [string, (fields: Fields) => boolean][] = [
	["merged", (f) => f.merged === "true"],
	["closed", (f) => f.state === "CLOSED"],
	["draft", (f) => f.draft === "true"],
	["conflicts", (f) => f.conflicts === "true"],
	...["fail", "cancelled", "approval", "pending"].map((ci): [string, (fields: Fields) => boolean] => [`ci-${ci}`, (f) => f.ci === ci]),
	["approved", (f) => f.ci === "pass" && f.approved === "true"],
	["ci-pass", (f) => f.ci === "pass"],
];

const stateOf = (kind: Link["kind"], fields: Fields) =>
	kind === "issue" ? (fields.closed === "true" ? "closed" : "open") : (PR_STATES.find(([, test]) => test(fields))?.[0] ?? "open");

/** Runs one `llm-prompts watch --timeout 0` call and adds each line it printed to `states`. Returns whether it ended in error, other than its timeout. */
async function watchRefs(kind: "pr" | "issue", refs: string[], states: Map<string, Fields>, signal?: AbortSignal): Promise<boolean> {
	const { source, until } = WATCHED[kind];
	let stdout = "";
	let failed = false;
	try {
		({ stdout } = await execFileAsync("llm-prompts", ["watch", source, ...refs, "--follow", "--until", until, "--timeout", "0", "--json"], { timeout: WATCH_TIMEOUT_MS, maxBuffer: WATCH_MAX_BUFFER_BYTES, signal }));
	} catch (error) {
		const { stdout: printed, code } = error as { stdout?: string; code?: unknown };
		stdout = printed ?? "";
		failed = code !== WATCH_TIMEOUT_EXIT;
	}
	for (const line of stdout.split("\n")) {
		try {
			const { source: label, fields } = JSON.parse(line) as { source: string; fields: Fields };
			states.set(`${kind} ${label.slice(source.length + 1)}`, fields);
		} catch {}
	}
	return failed;
}

/** The fields of each tracked link, read with one watch call per source. After a failed call, each ref it printed no line for is read in its own call, so one bad ref cannot hide the rest. A ref still unread is left out. */
export async function readStates(links: Link[], signal?: AbortSignal): Promise<Map<string, Fields>> {
	const states = new Map<string, Fields>();
	await Promise.all(
		(["pr", "issue"] as const).map(async (kind) => {
			const refs = [...new Set(links.filter((link) => link.kind === kind).map((link) => link.ref))];
			if (!refs.length || !(await watchRefs(kind, refs, states, signal)) || refs.length === 1 || signal?.aborted) return;
			const unread = refs.filter((ref) => !states.has(`${kind} ${ref}`));
			await Promise.all(unread.map((ref) => watchRefs(kind, [ref], states, signal)));
		}),
	);
	return states;
}

/** Sets each link's state and comments from what `readStates` read. Returns whether any changed. */
export function applyStates(links: Link[], states: Map<string, Fields>): boolean {
	let changed = false;
	for (const link of links) {
		const fields = link.kind === "link" ? undefined : states.get(`${link.kind} ${link.ref}`);
		if (!fields) continue;
		const state = stateOf(link.kind, fields);
		changed ||= state !== link.state || fields.comments !== link.comments;
		Object.assign(link, { state, comments: fields.comments });
	}
	return changed;
}

const prs = (links: Link[]) => links.filter((link) => link.kind === "pr");

/** Whether an ask waiting on its PRs can end: it has a PR and each PR merged. */
export const prsLanded = (links: Link[] = []) => prs(links).length > 0 && prs(links).every((link) => link.state === "merged");

const BLOCKED_STATES = ["conflicts", "ci-fail", "ci-cancelled"];

/** Why an ask waiting on its PRs needs action, or undefined. */
function waitingReason(links: Link[]): string | undefined {
	const blocked = prs(links).find((link) => BLOCKED_STATES.includes(link.state ?? ""));
	if (blocked) return `its PR has ${blocked.state}`;
	if (prs(links).some((link) => link.seen !== undefined && link.comments !== link.seen)) return "new PR comments";
	return undefined;
}

/** Why an ask's links say its status no longer fits, or undefined. A doing ask with a live fork has none, because the fork owns its PR. */
export function linkReason({ status, on, links = [] }: { status: string; on?: "pr"; links?: Link[] }, staffed: boolean): string | undefined {
	if (status === "done" || (status === "doing" && staffed)) return undefined;
	const states = prs(links).map((link) => link.state);
	const waiting = status === "waiting" && on === "pr";
	if (waiting) {
		const reason = waitingReason(links);
		if (reason) return reason;
	} else if (states.includes("merged")) return "its PR merged";
	if (states.includes("closed")) return "a PR closed unmerged";
	if (links.some((link) => link.kind === "issue" && link.state === "closed") && !states.some((state) => state && state !== "merged" && state !== "closed")) return "its issue closed";
	return undefined;
}

/** `#N state` of an ask's newest PR, else of its newest issue, or "". */
export function linkBadge(links: Link[] = []): string {
	const link = prs(links).at(-1) ?? links.filter((candidate) => candidate.kind === "issue").at(-1);
	return link ? ` #${link.ref.split("#")[1]}${link.state ? ` ${link.state}` : ""}` : "";
}
