import { hyperlink } from "@earendil-works/pi-tui";
import { installedSetting } from "../installed.ts";
import { queueWake } from "./queue/wake.ts";
import { ghReason, readUrl } from "./proc/gh-read.ts";
import { runner } from "./proc/runner.ts";
import { asAuthRejected, AuthRejected, clearRejected, setRejected } from "./proc/token.ts";

/** How often the state of links another extension's source reads is read again at most. GitHub links stream instead. */
export const LINK_REFRESH_MS = 300_000;
/** Seconds between the polls of a stream's watch. */
const STREAM_INTERVAL_S = "60";
/** How long after a stream's watch ends in error it starts again (PI_CONTEXT_STREAM_RETRY_MS overrides it), doubled on each failure in a row up to STREAM_RETRY_MAX_MS. */
const STREAM_RETRY_MS = 30_000;
const retryMs = () => Number(process.env.PI_CONTEXT_STREAM_RETRY_MS) || STREAM_RETRY_MS;
const STREAM_RETRY_MAX_MS = 600_000;
const WATCH_TIMEOUT_MS = 120_000;
const WATCH_TIMEOUT_EXIT = 124;
const WATCH_MAX_BUFFER_BYTES = 4 * 1024 * 1024;
const GH_TIMEOUT_MS = 30_000;
const GITHUB_URL = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/(pull|issues)\/(\d+)\b/;
const SHORT_REF = /^([\w.-]+\/[\w.-]+)#(\d+)$/;
const NUMBERLESS_REF = /^(?:#\d*|[\w.-]+\/[\w.-]+#?|(?:pr|pull request|issue)\s*#?\d*|https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(?:pull|issues)(?:\/\D.*)?\/?)$/i;
/** The longest URL shown as a link: Herdr drops a hyperlink over about 2000 characters. */
const MAX_URL_CHARS = 2000;
const GITHUB_URLS = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(?:pull|issues)\/\d+/g;

/** How many reads in a row a tracked link can fail before its ask shows as stale. */
const MISS_LIMIT = 3;

/** A link of an ask: a ref a link source matched, such as a GitHub PR or issue as `owner/repo#N`, or any other text (kind `link`), which is shown but never read. `events` holds what the last read showed, `held` the `user-approval` events of that read that wait one read before they wake the lead, `readAt` the UTC time it started, `eventsAt` the epoch ms of the read that last changed its events or comments, and `misses` how many reads in a row left it out. */
export type Link = { ref: string; kind: string; state?: string; events?: string[]; held?: string[]; comments?: string; seen?: string; readAt?: string; eventsAt?: number; misses?: number };
type Fields = Record<string, string>;

/**
 * A kind of link whose state the work extension reads. GitHub PRs and issues are built in.
 * Another extension adds one by answering `LINK_SOURCES_CHANNEL` on the pi event bus with `{ reply(source) }`.
 */
export type LinkSource = {
	/** The `kind` of its links. */
	kind: string;
	/** Whether its links merge, as a PR does: an ask waiting on them ends once all merged. */
	change?: boolean;
	/** The canonical ref, or undefined where the ref is not this source's. `kind` is the kind the caller named. */
	match(ref: string, kind?: string): string | undefined;
	/** The fields of each ref it read, keyed by ref. A `comments` field flags new comments when it changes. `since` is the UTC time the earliest previous read of these refs started, if any: events since then count. */
	read(refs: string[], signal?: AbortSignal, since?: string): Promise<Map<string, Fields | null>>;
	/** The short state shown next to the ask. */
	state(fields: Fields): string;
	/** The events the fields show, each `<name>` or `<name> <detail>`. The names are `merged`, `closed` (unmerged), `open` and those in `WAKE_TEXT`. `findings <count>` means unresolved review findings that need action, with bot-only notes left out. */
	events(fields: Fields): string[];
};

/** The pi event bus channel another extension answers with its link sources. */
export const LINK_SOURCES_CHANNEL = "work:link-sources";

/** The events a link newly shows that the lead is told of without starting its turn. */
const QUIET_EVENTS = new Set(["merged"]);

/** The text of each event the lead is told of when a link newly shows it, or undefined where its detail needs no action. */
const WAKE_TEXT: Record<string, (detail: string, ref: string) => string | undefined> = {
	"ci-failed": () => "failed CI",
	"ci-cancelled": () => "had CI cancelled",
	approval: () => "waits on CI approval",
	"user-approval": (head) => `waits on the user's approval at head ${head}${installedSetting("pinUserApproval") ? ": pin an ask for it" : ""}`,
	blocked: () => "is blocked",
	ready: () => "is ready for review",
	conflicts: () => "has a merge conflict: rebase it onto its base and push",
	dequeued: (_, ref) => queueWake("left the merge queue", ref),
	"queue-failed": (_, ref) => queueWake("failed its merge-queue checks", ref),
	idle: () => "has made no progress: resume its owner to check it",
	closed: () => "closed",
	open: () => "reopened",
	comment: () => "has new comments",
	findings: (count) => (Number(count) > 0 ? "has unresolved review findings: fix or resolve them" : undefined),
	pr: (detail) => `has fixing PR ${detail}`,
	merged: () => "merged",
};

const APPROVAL_LABEL = "pending:approval";
/** The label that says failed or pending checks block the PR, so it waits on CI. */
const CHECKS_LABEL = "blocked:checks";
const HEAD_LENGTH = 7;

/** Whether an open PR out of draft waits on a review GitHub requires, or, where GitHub requires none, carries the label that says it waits on the user's approval. */
const awaitsUser = (f: Fields) => f.state === "OPEN" && f.draft !== "true" && !(f.labels ?? "").split(",").includes(CHECKS_LABEL) && (f.review_required === "true" || (f.labels ?? "").split(",").includes(APPROVAL_LABEL));
const ciState = (ci: string): [string, (fields: Fields) => boolean] => [`ci-${ci}`, (f) => f.ci === ci];

/** Whether a PR merged into any branch: `merged` is true only for a merge into the default branch. */
const isMerged = (f: Fields) => f.merged === "true" || f.merged_any === "true";

const PR_STATES: [string, (fields: Fields) => boolean][] = [
	["merged", isMerged],
	["closed", (f) => f.state === "CLOSED"],
	["draft", (f) => f.draft === "true"],
	["conflicts", (f) => f.conflicts === "true"],
	ciState("fail"),
	ciState("cancelled"),
	["approval", awaitsUser],
	ciState("approval"),
	ciState("pending"),
	["approved", (f) => f.ci === "pass" && f.approved === "true"],
	["ci-pass", (f) => f.ci === "pass"],
];

const PR_EVENTS: [string, (fields: Fields) => boolean][] = [
	["merged", isMerged],
	["closed", (f) => f.state === "CLOSED" && !isMerged(f)],
	["open", (f) => f.state === "OPEN"],
	["ci-failed", (f) => f.ci === "fail"],
	["ci-cancelled", (f) => f.ci === "cancelled"],
	["approval", (f) => f.ci === "approval"],
	["conflicts", (f) => f.conflicts === "true"],
	["dequeued", (f) => f.dequeued === "true"],
	["queue-failed", (f) => f.queue_failed === "true"],
	["idle", (f) => f.idle === "true"],
	["blocked", (f) => f.blocked === "true" && !(f.ci === "pending" && (f.labels ?? "").split(",").every((label) => !label.startsWith("blocked") || label === CHECKS_LABEL || label === "blocked:dependencies" || (label === "blocked:conflicts" && f.conflicts !== "true")))],
];

const listed = (name: string, value = "") => value.split(",").filter(Boolean).map((item) => `${name} ${item}`);

/** Adds each line of watch output to `states`. Returns whether it added any. */
function collect(stdout: string, source: string, states: Map<string, Fields | null>): boolean {
	const before = states.size;
	for (const line of stdout.split("\n")) {
		try { const { source: label, fields } = JSON.parse(line) as { source: string; fields: Fields }; if (label.startsWith(`${source} `)) states.set(label.slice(source.length + 1), fields); } catch {}
	}
	return states.size > before;
}

/** Runs one `fai-prompts watch --timeout 0` call and adds each line it printed to `states`. Returns whether it ended in error, other than its timeout. Throws `AuthRejected` where GitHub rejected the token. */
async function watchRefs(source: string, args: string[], refs: string[], states: Map<string, Fields | null>, signal?: AbortSignal): Promise<boolean> {
	let stdout = "", failed = false, unreadable = false;
	try {
		({ stdout } = await runner.execFile("fai-prompts", ["watch", source, ...refs, "--follow", ...args, "--timeout", "0", "--json"], { timeout: WATCH_TIMEOUT_MS, maxBuffer: WATCH_MAX_BUFFER_BYTES, signal }));
	} catch (error) {
		const { stdout: printed, code } = error as { stdout?: string; code?: unknown };
		stdout = printed ?? "";
		failed = code !== WATCH_TIMEOUT_EXIT;
		unreadable = failed && !isNotFound(error);
		const auth = asAuthRejected(error);
		if (auth) { setRejected(auth.reason); throw auth; }
	}
	if (collect(stdout, source, states) && !failed) clearRejected();
	if (unreadable) for (const ref of refs) if (refs.length === 1 && !states.has(ref)) states.set(ref, null);
	return failed;
}

/** The fields of each ref, read with one watch call. Each ref it printed no line for, as a GitHub request that failed prints none, is read again in its own call, so one bad ref cannot hide the rest. A ref still unread is left out, or null where GitHub could not be read (a rate limit or network error), which is no miss. */
async function watchAll(source: string, args: string[], refs: string[], signal?: AbortSignal): Promise<Map<string, Fields | null>> {
	const states = new Map<string, Fields | null>();
	await watchRefs(source, args, refs, states, signal);
	if (!signal?.aborted) await Promise.all(refs.filter((ref) => !states.has(ref)).map((ref) => watchRefs(source, args, [ref], states, signal)));
	return states;
}

type GithubSource = LinkSource & {
	/** Starts a long-lived watch of `refs` that calls `onFields` with the fields of a ref each time one of the fields it tracks changes, until `signal` aborts. */
	stream(refs: string[], onFields: (ref: string, fields: Fields) => void, onFail: (notFound: boolean) => void, signal: AbortSignal, since?: string): void;
};

/** Runs `fai-prompts watch` with `args` until `signal` aborts, calling `onFields` with each line it prints. A watch that ends in error starts again after a backoff. One that ends cleanly, as it does once every ref reached a terminal state, does not. */
function follow(args: string[], source: string, onFields: (ref: string, fields: Fields) => void, onFail: (notFound: boolean) => void, signal: AbortSignal, retry = retryMs()): void {
	if (signal.aborted) return;
	const child = runner.spawn("fai-prompts", args, { signal, stdio: ["ignore", "pipe", "pipe"] });
	let errors = "";
	child.stderr?.setEncoding("utf8").on("data", (chunk: string) => (errors = (errors + chunk).slice(-1000)));
	child.unref();
	(child.stdout as unknown as { unref(): void }).unref();
	let buffer = "";
	let ended = false;
	child.stdout.setEncoding("utf8").on("data", (chunk: string) => {
		const lines = (buffer + chunk).split("\n");
		buffer = lines.pop() ?? "";
		for (const line of signal.aborted ? [] : lines) {
			try {
				const { source: label, fields } = JSON.parse(line) as { source: string; fields: Fields };
				if (!label.startsWith(`${source} `)) continue;
				retry = retryMs(); clearRejected();
				onFields(label.slice(source.length + 1), fields);
			} catch {}
		}
	});
	const end = (failed: boolean) => {
		if (ended || signal.aborted) return;
		ended = true;
		if (!failed) return;
		const auth = asAuthRejected({ stderr: errors }); if (auth) setRejected(auth.reason);
		onFail(auth ? false : isNotFound({ stderr: errors }));
		setTimeout(() => follow(args, source, onFields, onFail, signal, Math.min(retry * 2, STREAM_RETRY_MAX_MS)), retry).unref();
	};
	child.on("error", () => end(true));
	child.on("close", (code) => end(code !== 0));
}

/** A GitHub link source for any repo, reading through `fai-prompts watch <source> --until <until>`, with `--since` where `since` is set, and streaming changes to `fields`. */
const github = (kind: string, path: string, source: string, until: string, fields: string[], since = false): Omit<GithubSource, "state" | "events"> => {
	const sinceArgs = (time?: string) => (since && time ? ["--since", time] : []);
	return {
		kind,
		match(ref, named) {
			const url = GITHUB_URL.exec(ref);
			if (url) return url[2] === path ? `${url[1]}#${url[3]}` : undefined;
			return named === kind && SHORT_REF.test(ref) ? ref : undefined;
		},
		read: (refs, signal, time) => watchAll(source, ["--until", until, ...sinceArgs(time)], refs, signal),
		stream: (refs, onFields, onFail, signal, time) =>
			follow(["watch", source, ...refs, "--follow", ...fields.flatMap((field) => ["--until", `changed:${field}`]), "--until", "state=OPEN", ...sinceArgs(time), "--interval", STREAM_INTERVAL_S, "--json"], source, onFields, onFail, signal),
	};
};

const PR_FIELDS = ["state", "merged", "draft", "conflicts", "ci", "review_required", "labels", "head", "dequeued", "queue_failed", "idle", "blocked", "comments", "approved", "merged_any"];
const ISSUE_FIELDS = ["state", "closed", "comments", "prs"];

const GITHUB: GithubSource[] = [
	{ ...github("pr", "pull", "gh-pr", "merged", PR_FIELDS, true), change: true, state: (f) => PR_STATES.find(([, test]) => test(f))?.[0] ?? "open", events: (f) => [...PR_EVENTS.filter(([, test]) => test(f)).map(([name]) => name), ...(awaitsUser(f) ? [`user-approval ${(f.head ?? "").slice(0, HEAD_LENGTH)}`] : []), ...listed("comment", f.comments)] },
	{ ...github("issue", "issues", "gh-issue", "closed", ISSUE_FIELDS), state: (f) => (f.closed === "true" ? "closed" : "open"), events: (f) => [f.closed === "true" ? "closed" : "open", ...listed("comment", f.comments), ...listed("pr", f.prs)] },
];

/** Whether a link's state streams from a long-lived watch, as a GitHub PR or issue does, instead of being read every LINK_REFRESH_MS. */
export const streamed = (link: Link) => GITHUB.some((source) => source.kind === link.kind);

let bus: { emit(channel: string, data: unknown): void } | undefined;

/** Sets the pi event bus that other extensions answer `LINK_SOURCES_CHANNEL` on. */
export function useLinkSources(events: typeof bus): void {
	bus = events;
}

/** The link sources other extensions give, then the GitHub ones, so another source can claim a ref first. */
function sources(): LinkSource[] {
	const added: LinkSource[] = [];
	try {
		bus?.emit(LINK_SOURCES_CHANNEL, { reply: (source: LinkSource) => added.push(source) });
	} catch {}
	return [...added, ...GITHUB];
}

export function parseLink(ref: string, kind?: string): Link {
	for (const source of sources()) {
		const matched = source.match(ref, kind);
		if (matched) return { ref: matched, kind: source.kind };
	}
	if (SHORT_REF.test(ref) && !kind) throw new Error(`say kind pr or issue for ${ref}`);
	if (NUMBERLESS_REF.test(ref.trim())) throw new Error(`${ref} names a GitHub repo, PR or issue without a full ref. Use owner/repo#N or a full GitHub URL with the number`);
	return { ref, kind: "link" };
}

/** Whether a failed `gh api` call got a 404, which `gh` reports on stderr and in the response body on stdout. */
const isNotFound = (error: unknown) => /HTTP 404|"status":\s*"404"/.test(["stderr", "stdout"].map((stream) => String((error as Record<string, unknown>)[stream] ?? "")).join("\n"));

/** The error for a ref GitHub has no item for, naming the repo of the same owner with the most similar name where there is one. */
async function missing(ref: string, cwd: string): Promise<Error> {
	const [slug, number] = ref.split("#");
	const [owner, name] = slug.split("/");
	const names = await runner.execFile("gh", ["repo", "list", owner, "--limit", "200", "--json", "name", "--jq", ".[].name"], { cwd, timeout: GH_TIMEOUT_MS }).then(({ stdout }) => stdout.split("\n").filter(Boolean), () => []);
	const similar = names.filter((other) => other !== name && (name.includes(other) || other.includes(name))).sort((a, b) => b.length - a.length)[0];
	return new Error(`${ref} does not exist or GitHub cannot read it${similar ? `. Did you mean ${owner}/${similar}#${number}?` : ""}`);
}

/** Like `parseLink`, but reads the kind of an `owner/repo#N` ref without one from GitHub through `gh api`, run in `cwd`. Returns the link at once where no read is needed. */
export function resolveLink(ref: string, kind: string | undefined, cwd: string): Link | Promise<Link> {
	const short = kind ? null : SHORT_REF.exec(ref);
	if (!short || sources().some((source) => source.match(ref))) return parseLink(ref, kind);
	return readUrl(short[1], short[2], cwd).then(
		(url) => ({ url: GITHUB_URL.exec(url), reason: "" }),
		(error) => {
			if (isNotFound(error)) return missing(ref, cwd).then((failure) => { throw failure; });
			if (error instanceof AuthRejected) throw error;
			return { url: null, reason: ghReason(error) };
		},
	).then(({ url, reason }) => {
		if (!url) throw new Error(`GitHub could not be read to tell whether ${ref} is a PR or an issue${reason ? ` (${reason})` : ""}. Say kind pr or issue`);
		return parseLink(ref, url[2] === "pull" ? "pr" : "issue");
	});
}

/**
 * Checks through `gh api`, run in `cwd`, that a GitHub PR or issue link exists and is of its kind. Throws where it is not, naming a similarly named repo of the same owner where one exists.
 * Returns a note to show where GitHub could not be read, else "".
 */
export async function checkLink(link: Link, cwd: string): Promise<string> {
	const [slug, number] = link.ref.split("#");
	if (!GITHUB.some((source) => source.kind === link.kind)) return "";
	let url: RegExpExecArray | null;
	try {
		url = GITHUB_URL.exec(await readUrl(slug, number, cwd));
	} catch (error) {
		if (error instanceof AuthRejected) throw error;
		if (!isNotFound(error)) return " (unverified: GitHub could not be read)";
		throw await missing(link.ref, cwd);
	}
	const kind = url?.[2] === "pull" ? "pr" : url && "issue";
	if (kind && kind !== link.kind) throw new Error(`${link.ref} is ${kind === "pr" ? "a PR" : "an issue"}, not ${kind === "pr" ? "an issue" : "a PR"}. Link it with kind ${kind}`);
	return "";
}

/** The issue a PR closes, read through `gh pr view`, run in `cwd`. Empty where it closes none or several, or GitHub could not be read. */
export async function closingIssue(pr: Link, cwd: string): Promise<Link[]> {
	const [slug, number] = pr.ref.split("#");
	if (pr.kind !== "pr" || !SHORT_REF.test(pr.ref)) return [];
	const { stdout } = await runner.execFile("gh", ["pr", "view", number, "-R", slug, "--json", "closingIssuesReferences", "--jq", ".closingIssuesReferences[].url"], { cwd, timeout: GH_TIMEOUT_MS }).catch(() => ({ stdout: "" }));
	const urls = stdout.split("\n").map((line) => GITHUB_URL.exec(line.trim())).filter((found) => found?.[2] === "issues");
	return urls.length === 1 && urls[0] ? [{ ref: `${urls[0][1]}#${urls[0][3]}`, kind: "issue" }] : [];
}

/** The GitHub PR and issue URLs in a fork's ref. */
export const refLinks = (ref = ""): Link[] => [...new Set(ref.match(GITHUB_URLS) ?? [])].map((url) => parseLink(url));

type Read = { state: string; events: string[]; comments?: string; readAt: string };
const now = () => new Date().toISOString().replace(/\.\d+Z$/, "Z");
const since = (links: Link[]) => links.flatMap((link) => link.readAt ?? []).sort()[0];
const toRead = (source: LinkSource, fields: Fields, readAt: string): Read => ({ state: source.state(fields), events: source.events(fields), comments: fields.comments, readAt });

/** Streams the state of the GitHub links of `links`, with one long-lived watch per source, calling `onStates` with the read of a ref each time it changes, until `signal` aborts. A watch that fails with a not-found passes its links as `missed`. */
export function streamStates(links: Link[], onStates: (states: Map<string, Read>, missed: Link[]) => void, signal: AbortSignal): void {
	for (const source of GITHUB) {
		const own = links.filter((link) => link.kind === source.kind);
		const refs = [...new Set(own.map((link) => link.ref))];
		if (refs.length) source.stream(refs, (ref, fields) => onStates(new Map([[`${source.kind} ${ref}`, toRead(source, fields, now())]]), []), (notFound) => onStates(new Map(), notFound ? own : []), signal, since(own));
	}
}

/** What each source read of the tracked links, keyed by `<kind> <ref>`. A source whose whole read fails maps its links to null. Throws `AuthRejected` where GitHub rejected the token. */
export async function readStates(links: Link[], signal?: AbortSignal): Promise<Map<string, Read | null>> {
	const states = new Map<string, Read | null>();
	const readAt = now();
	await Promise.all(
		sources().map(async (source) => {
			const own = links.filter((link) => link.kind === source.kind);
			const refs = [...new Set(own.map((link) => link.ref))];
			if (!refs.length) return;
			try {
				for (const [ref, fields] of await source.read(refs, signal, since(own))) states.set(`${source.kind} ${ref}`, fields && toRead(source, fields, readAt));
			} catch (error) {
				if (error instanceof AuthRejected) throw error;
				for (const ref of refs) states.set(`${source.kind} ${ref}`, null);
			}
		}),
	);
	return states;
}

const wakeText = (event: string, ref: string) => {
	const [name, ...detail] = event.split(" ");
	return WAKE_TEXT[name]?.(detail.join(" "), ref);
};

/** `pinned` widened to every link of `links` where an open ask pins any of them, so one pinned ask covers all PRs of its work. */
export const pinnedFor = (links: Link[], pinned: string[]): string[] => (links.some((link) => pinned.includes(link.ref)) ? [...pinned, ...links.map((link) => link.ref)] : pinned);

/** The wake lines a read of `link` gives now (a `pr` event for a PR in `own`, the ask's links, gives none), whether any is urgent, and the fresh `user-approval` events held back to the next read. */
const wakesOf = (link: Link, read: Read, pinned: string[], own: Link[], claimed: string[]) => {
	const fresh = link.events ? read.events.filter((event) => !link.events?.includes(event)) : [];
	const held = fresh.filter((event) => event.startsWith("user-approval "));
	const live = [...fresh.filter((event) => !held.includes(event)), ...(link.held ?? []).filter((event) => read.events.includes(event))].filter((event) => wakeText(event, link.ref) && !own.some((pr) => pr.kind === "pr" && `pr ${pr.ref}`.toLowerCase() === event.toLowerCase()) && !claimed.includes(event.toLowerCase()) && !(pinned.includes(link.ref) && event.startsWith("user-approval ")));
	return { held, woke: live.map((event) => `${link.ref} ${wakeText(event, link.ref)}`), urgent: live.some((event) => !QUIET_EVENTS.has(event.split(" ")[0])) };
};

/** Whether a read of `link` differs from what it holds, with `held` the events it holds back. */
const differs = (link: Link, read: Read, held: string[]) => link.misses !== undefined || held.join() !== (link.held ?? []).join() || read.state !== link.state || read.comments !== link.comments || read.events.join() !== link.events?.join() || read.readAt !== link.readAt;

/** Stamps `link.eventsAt` where a read changes its events or comments. */
const stampEvents = (link: Link, read: Read) => {
	if (read.events.join() !== link.events?.join() || read.comments !== link.comments) link.eventsAt = Date.now();
};

/** A read no older than the one `link` holds, else null (not a miss). */
const newer = (link: Link, read?: Read | null) => (read && link.readAt && read.readAt < link.readAt ? null : read);

/** Sets each link's state, events and comments from what `readStates` read, and on its first read the comments as its `seen` baseline, and counts a miss on each link of `tracked` a read that ran left out. Returns whether any changed, a `<ref> <text>` line for each wake event a link newly shows since its last read (a `user-approval` event wakes on the next read that still shows it), and whether any of those is `urgent`, one not in QUIET_EVENTS. A link in `pinned` (PRs an open ask pins) never wakes on `user-approval`. A `pr` event for a PR in `claimed` (lowercase `pr <ref>` of PRs other asks link) never wakes. */
export function applyStates(links: Link[], states: Map<string, Read | null>, tracked: Link[] = [], pinned: string[] = [], claimed: string[] = []): { changed: boolean; woke: string[]; urgent: boolean } {
	let [changed, urgent] = [false, false];
	const woke: string[] = [];
	for (const link of links) {
		const read = link.kind === "link" ? undefined : newer(link, states.get(`${link.kind} ${link.ref}`));
		if (!read) {
			if (read === undefined && tracked.some((own) => own.ref === link.ref && own.kind === link.kind)) [link.misses, changed] = [(link.misses ?? 0) + 1, true];
			continue;
		}
		const wakes = wakesOf(link, read, pinned, links, claimed);
		woke.push(...new Set(wakes.woke));
		urgent ||= wakes.urgent;
		changed ||= differs(link, read, wakes.held);
		stampEvents(link, read);
		[link.misses, link.held] = [undefined, wakes.held.length ? wakes.held : undefined];
		if (!link.events) link.seen ??= read.comments;
		Object.assign(link, read);
	}
	return { changed, woke, urgent };
}

const shows = (link: Link, event: string) => link.events?.includes(event) ?? false;

/** The links that merge, as PRs do. */
const changes = (links: Link[]) => {
	const kinds = new Set(sources().filter((source) => source.change).map((source) => source.kind));
	return links.filter((link) => kinds.has(link.kind));
};

/** Whether an ask can wait on its PRs: it links one, and each read open or merged, so all can merge and end it. */
export const prsWaitable = (links: Link[] = []) => changes(links).length > 0 && changes(links).every((link) => link.events !== undefined && !shows(link, "closed"));

/** Whether an ask with no change links can wait on its tracked links, such as an upstream issue: it links one, and each read open, so a close wakes the lead. */
export const issuesWaitable = (links: Link[] = []) => {
	const tracked = links.filter((link) => link.kind !== "link");
	return changes(links).length === 0 && tracked.length > 0 && tracked.every((link) => link.events !== undefined && !shows(link, "closed"));
};

/** Whether every tracked link of an ask is terminal: a PR merged or, where another PR merged, closed unmerged, and each other tracked link closed. An ask with no tracked links never lands. */
export const linksLanded = (links: Link[] = []) => {
	const tracked = links.filter((link) => link.kind !== "link");
	const prs = changes(tracked);
	return tracked.length > 0 && tracked.every((link) => (prs.includes(link) ? shows(link, "merged") || (shows(link, "closed") && prs.some((pr) => shows(pr, "merged"))) : shows(link, "closed"))) && (prs.length === 0 || prs.some((pr) => shows(pr, "merged")));
};

const UNREADY = new Set(["draft", "conflicts", "ci-approval"]);

/** Whether a finished fork can leave an ask to its PRs: each read merged, or open out of draft, conflicts and CI approval, with no comments since its `seen` baseline and nothing to act on. */
export const prsReady = (links: Link[] = []) => prsWaitable(links) && changes(links).every((link) => !UNREADY.has(link.state ?? "") && link.comments === link.seen) && !waitingReason(links);

/** Whether one of an ask's PRs waits on the user's approval. */
export const awaitsApproval = (links: Link[] = []) => changes(links).some((link) => link.state === "approval");

/** The first PR or other change an ask links that is not read yet. */
export const firstUnread = (links: Link[] = []) => changes(links).find((link) => link.events === undefined);

/** Whether an ask links a PR not read yet. */
export const prsUnread = (links: Link[] = []) => Boolean(firstUnread(links));

/** Why an ask's open PRs need action, or undefined. New comments count only where `comments` is set, and a draft only where `draft` is. */
function waitingReason(links: Link[], comments = true, draft = true): string | undefined {
	const open = changes(links).filter((link) => link.state !== "merged" && link.state !== "closed");
	const blocked = open
		.flatMap((link) => (link.events ?? []).filter((event) => ["ci-failed", "ci-cancelled", "conflicts", "dequeued", "queue-failed", "idle", "blocked", "findings"].includes(event.split(" ")[0])).map((event) => wakeText(event, link.ref)))
		.find(Boolean);
	if (blocked) return `its PR ${blocked}`;
	if (draft && open.some((link) => link.state === "draft")) return "its PR is a draft: mark it ready";
	if (comments && open.some((link) => link.seen !== undefined && link.comments !== link.seen)) return "new PR comments";
	return undefined;
}

/** The page of a link: a GitHub PR or issue as `owner/repo#N`, or a ref that is a URL. Undefined for other text or a URL over `MAX_URL_CHARS`. */
export function linkUrl({ ref, kind }: Link): string | undefined {
	const [, repo, number] = SHORT_REF.exec(ref) ?? [];
	const url = repo && (kind === "pr" || kind === "issue") ? `https://github.com/${repo}/${kind === "pr" ? "pull" : "issues"}/${number}` : /^https?:\/\/\S+$/.test(ref) ? ref : undefined;
	return url && url.length <= MAX_URL_CHARS ? url : undefined;
}

/** `text` (default the ref) of a link as a markdown link, or as plain text where the link has no URL. */
export function linkMarkdown(link: Link, text = link.ref): string {
	const url = linkUrl(link);
	return url ? `[${text}](${url})` : text;
}

/** `text` of a link as a terminal hyperlink, or as plain text where the link has no URL. */
function terminalLink(link: Link, text: string): string {
	const url = linkUrl(link);
	return url ? hyperlink(text, url) : text;
}

/** Whether some PR merged and none is still open, unless `skip`. */
const allMerged = (own: Link[], skip: boolean) => !skip && own.some((link) => shows(link, "merged")) && !own.some((link) => link.events && !shows(link, "merged") && !shows(link, "closed"));

/** Why an ask's links say its status no longer fits, or undefined. A PR that needs action flags an ask in any state but done. A draft PR does not flag a doing ask with a live fork, whose own push cycle drafts it. A waiting ask with a live fork, or that waited (at `at`) after its PRs' last change, has no wait reason, because someone already saw the event. */
export function linkReason({ status, on, links = [], at = 0 }: { status: string; on?: "pr"; links?: Link[]; at?: number }, staffed: boolean): string | undefined {
	if (status === "done") return undefined;
	const own = changes(links);
	const waiting = status === "waiting" && on === "pr";
	const seen = waiting && (staffed || own.every((link) => (link.eventsAt ?? Infinity) < at));
	const reason = seen ? undefined : waitingReason(links, waiting, !(status === "doing" && staffed));
	if (reason) return reason;
	if (status === "doing" && staffed) return undefined;
	const lost = links.find((link) => (link.misses ?? 0) >= MISS_LIMIT);
	if (lost) return `${lost.ref} could not be read ${MISS_LIMIT} times in a row: check it still exists`;
	if (allMerged(own, status === "waiting" && !waiting)) return "its PR merged";
	if (own.some((link) => shows(link, "closed"))) return "a PR closed unmerged";
	if (links.some((link) => !own.includes(link) && shows(link, "closed")) && !own.some((link) => link.events && !shows(link, "merged") && !shows(link, "closed"))) return "its issue closed";
	return undefined;
}

/** `#N state` (or `<ref> state` for a ref with no number) of an ask's newest PR, else of its newest other read link, or "". With a PR, its newest issue comes first. */
export function linkBadge(links: Link[] = [], linked = false): string {
	const pr = changes(links).at(-1);
	const shown = pr ? [links.filter((link) => link.kind === "issue").at(-1), pr] : [links.filter((candidate) => candidate.kind !== "link").at(-1)];
	return shown.map((link) => {
		if (!link) return "";
		const number = link.ref.match(/#(\d+)$/)?.[1];
		const label = number ? `#${number}` : link.ref;
		return ` ${linked ? terminalLink(link, label) : label}${link.state ? ` ${link.state}` : ""}`;
	}).join("");
}

/** The refs of an ask's PRs that are neither merged nor closed, so the ask cannot end yet. */
export const openPrs = (links: Link[] = []) => changes(links).filter((link) => !shows(link, "merged") && !shows(link, "closed")).map((link) => link.ref);
