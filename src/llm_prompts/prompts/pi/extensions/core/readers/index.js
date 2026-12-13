// The readers behind the watcher context sources: each turns the items it knows into a short list matched against the turn's delta. Keep it free of pi imports.

import { textOf } from "../value/index.js";

export const MAX_ITEMS = 8;
export const MAX_TITLE_CHARS = 100;
export const ISSUE_CACHE_MS = 10 * 60 * 1000;
export const ISSUE_LIMIT = 100;
export const GH_TIMEOUT_MS = 20_000;
const TOKEN = /[a-z0-9][a-z0-9._/-]{2,}/g;
const STOPWORDS = new Set(["the", "and", "for", "fix", "add", "with", "that", "this", "from", "not", "are", "was", "but", "use", "new"]);
const tokensOf = (/** @type {string} */ text) => new Set((text.toLowerCase().match(TOKEN) ?? []).filter((token) => !STOPWORDS.has(token)));

/**
 * One `- <id>: <title>` line per item that shares a token with the delta, the closest matches first, at most MAX_ITEMS, or empty with no match.
 * @param {{ id: string, title: string }[]} items
 * @param {string} delta
 */
export function shortlist(items, delta) {
	const wanted = tokensOf(delta);
	return items
		.map((item) => ({ item, hits: [...tokensOf(`${item.id} ${item.title}`)].filter((token) => wanted.has(token)).length }))
		.filter(({ hits }) => hits)
		.sort((a, b) => b.hits - a.hits)
		.slice(0, MAX_ITEMS)
		.map(({ item }) => `- ${item.id}: ${item.title.replace(/\s+/g, " ").trim().slice(0, MAX_TITLE_CHARS)}`)
		.join("\n");
}

/**
 * The memory project whose registered path holds `here` most closely, else undefined.
 * @param {string} here
 * @param {(op: string, args: object) => Promise<any>} call
 * @returns {Promise<string | undefined>}
 */
export const projectOf = async (here, call) => {
	/** @type {Record<string, string[]>} */
	const paths = await call("project-paths", {});
	return Object.entries(paths)
		.flatMap(([name, dirs]) => dirs.filter((dir) => here === dir || here.startsWith(`${dir}/`)).map((dir) => ({ name, length: dir.length })))
		.sort((a, b) => b.length - a.length)[0]?.name;
};

/**
 * The memory tasks of the project holding `cwd` and of global that match the delta. `call` runs a memory server operation and rejects when the server is down.
 * @param {{ cwd: () => string, call: (op: string, args: object) => Promise<any> }} reader
 * @returns {(delta: string) => Promise<string>}
 */
export const memoryTasks = ({ cwd, call }) => async (delta) => {
	const project = await projectOf(cwd(), call);
	const rows = await call("surface-relevant", { projects: [...(project ? [project] : []), "global"], message: delta, limit: 20 });
	return shortlist(
		rows.filter((/** @type {{ entity: string, status?: string }} */ row) => row.entity.startsWith("task/") && row.status !== "resolved").map((/** @type {{ entity: string, content?: string }} */ row) => ({ id: row.entity, title: row.content ?? "" })),
		delta,
	);
};

/**
 * The open issues of `repos()` that match the delta, each repo's list kept ISSUE_CACHE_MS. `list` returns a repo's open issues.
 * @param {{ repos: () => string[], list: (repo: string) => Promise<{ number: number, title: string }[]>, now?: () => number }} reader
 * @returns {(delta: string) => Promise<string>}
 */
export const githubIssues = ({ repos, list, now = Date.now }) => {
	/** @type {Map<string, { at: number, issues: Promise<{ number: number, title: string }[]> }>} */
	const cache = new Map();
	const issuesOf = (/** @type {string} */ repo) => {
		const known = cache.get(repo);
		if (known && now() - known.at < ISSUE_CACHE_MS) return known.issues;
		const issues = list(repo).catch(() => known?.issues ?? []);
		cache.set(repo, { at: now(), issues });
		return issues;
	};
	return async (delta) => {
		const all = await Promise.all(repos().map(async (repo) => (await issuesOf(repo)).map(({ number, title }) => ({ id: `${repo}#${number}`, title }))));
		return shortlist(all.flat(), delta);
	};
};

export const DEFAULT_MEMORY_URL = "http://localhost:8000/mcp";

/**
 * The memory server URL: the env value, else the url of the `memory` server in an mcp.json text, else the default, which is mcp-memory's last-resort port.
 * @param {string | undefined} envUrl
 * @param {string | undefined} [mcpJson]
 */
export function memoryUrl(envUrl, mcpJson) {
	if (envUrl) return envUrl;
	try {
		return JSON.parse(mcpJson ?? "").mcpServers?.memory?.url || DEFAULT_MEMORY_URL;
	} catch {
		return DEFAULT_MEMORY_URL;
	}
}

/**
 * A memory server call over HTTP at `url`, the server's MCP URL.
 * @param {string | undefined} url
 * @returns {(op: string, args: object) => Promise<any>}
 */
export const memoryCall = (url) => async (op, args) => {
	if (!url) throw new Error("no memory server URL");
	const response = await fetch(`${url.replace(/\/+$/, "").replace(/\/mcp$/, "")}/api/call/${op}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args) });
	if (!response.ok) throw new Error(`memory ${op}: ${response.status}`);
	return response.json();
};

/** The `gh issue list` arguments for a repo's open issues. @param {string} repo */
export const issueListArgs = (repo) => ["issue", "list", "--repo", repo, "--state", "open", "--json", "number,title", "--limit", String(ISSUE_LIMIT)];

/** @param {{content?: unknown}} message */
const messageText = (message) => (Array.isArray(message.content) ? textOf(message.content) : String(message.content ?? "")).trim();

/**
 * The last `n` lead replies, each with the user message that answered it, as one list.
 * @param {ReadonlyArray<{type: string, message?: any}>} entries
 * @param {number} [n]
 */
export function recentReplies(entries, n = 3) {
	const pairs = [];
	let lead = "";
	for (const entry of entries) {
		const message = entry.type === "message" ? entry.message : undefined;
		if (message?.role === "assistant") lead = messageText(message) || lead;
		else if (message?.role === "user" && lead) {
			pairs.push(`- lead: ${lead}\n  user: ${messageText(message)}`);
			lead = "";
		}
	}
	return pairs.slice(-n).join("\n");
}
