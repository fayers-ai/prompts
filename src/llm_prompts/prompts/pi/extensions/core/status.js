// Shared by the pi extension and the Claude Code mod: the text of the context and prompt cache status row and of the status view. Keep it free of pi and Claude Code imports.

const MS_PER_MINUTE = 60_000;
const RATE_WINDOW_MINUTES = 5;
const TOKENS_PER_K = 1000;
const TOKENS_PER_M = 1_000_000;
const TOKENS_PER_B = 1_000_000_000;
const WHOLE_DOLLARS_FROM = 100;

/** @param {number} tokens */
export function formatTokens(tokens) {
	if (tokens < TOKENS_PER_K) return String(tokens);
	if (tokens < TOKENS_PER_M) return `${Math.round(tokens / TOKENS_PER_K)}k`;
	return tokens < TOKENS_PER_B ? `${(tokens / TOKENS_PER_M).toFixed(1)}M` : `${(tokens / TOKENS_PER_B).toFixed(1)}B`;
}

/** @param {number} cost */
export const formatDollars = (cost) => `$${cost.toFixed(cost < WHOLE_DOLLARS_FROM ? 2 : 0)}`;

/**
 * Adds a sample of the token total to the history and returns the tokens per minute over the last few minutes.
 * @param {{ at: number, tokens: number }[]} history
 * @param {number} at
 * @param {number} tokens
 */
export function trackRate(history, at, tokens) {
	history.push({ at, tokens });
	while (history[0].at < at - RATE_WINDOW_MINUTES * MS_PER_MINUTE) history.shift();
	const minutes = (at - history[0].at) / MS_PER_MINUTE;
	return minutes > 0 ? Math.max(0, Math.round((tokens - history[0].tokens) / minutes)) : 0;
}

/**
 * @param {{ isWarm: boolean, expiresAt?: number } | undefined} cache
 * @param {number} now
 */
function cacheLabel(cache, now) {
	if (!cache) return "cache: none";
	if (!cache.isWarm || cache.expiresAt === undefined) return "cache: cold";
	return `cache: warm ${Math.max(0, Math.ceil((cache.expiresAt - now) / MS_PER_MINUTE))}m`;
}

export const GIT_STATUS_ARGS = ["git", "status", "--short", "--branch"];

/**
 * The branch, its tracking state and the dirty file count, from `git status --short --branch` output, or unavailable without it.
 * @param {string | undefined} porcelain
 */
export function formatGit(porcelain) {
	if (porcelain === undefined) return "unavailable";
	const [header = "", ...changes] = porcelain.split("\n").filter(Boolean);
	const [, branch, tracking] = /^## (.+?)(?:\.\.\.\S+)?(?: \[(.+)\])?$/.exec(header) ?? [];
	return `${branch ?? header}${tracking ? ` [${tracking}]` : ""}, ${changes.length} dirty`;
}

/**
 * A titled group of the status view, indented, or the title with none.
 * @param {string} title
 * @param {string[]} lines
 */
export const group = (title, lines) => (lines.length ? [`${title}:`, ...lines.map((line) => `  ${line}`)] : [`${title}: none`]);

/**
 * The pinned asks as lines of the waiting group.
 * @param {{ id: string, text: string }[]} asks
 */
export const askRows = (asks) => asks.map(({ id, text }) => `ask ${id}: ${text}`);

/**
 * The status row of the context use and the prompt cache.
 * @param {{ context: { percent?: number }, promptCache?: { isWarm: boolean, expiresAt?: number } }} usage
 * @param {number} now
 */
export const usageRow = (usage, now) => `ctx ${usage.context.percent === undefined ? "-" : `${usage.context.percent}%`} | ${cacheLabel(usage.promptCache, now)}`;

/**
 * The billed token total, its pace per minute and the cost, as the pi footer shows them.
 * @param {number} tokens
 * @param {number} rate
 * @param {number | undefined} cost
 */
export const paceLabel = (tokens, rate, cost) => `\u03a3${formatTokens(tokens)} ${formatTokens(rate)}/min${cost === undefined ? "" : ` ${formatDollars(cost)}`}`;

/**
 * The usage items a frontend's own status line shows, so its footer leaves them out: `context`, `cache` and `cost`.
 * @type {readonly string[]}
 */
export const NO_NATIVE_STATUS = Object.freeze([]);

/**
 * The usage row of the items the frontend's own status line does not already show.
 * @param {{ context: { percent?: number }, promptCache?: { isWarm: boolean, expiresAt?: number }, cost?: { usd?: number } }} usage
 * @param {number} now
 * @param {number} tokens
 * @param {number} rate
 * @param {readonly string[]} [native]
 */
export const footerUsageRow = (usage, now, tokens, rate, native = NO_NATIVE_STATUS) =>
	[
		native.includes("context") ? undefined : `ctx ${usage.context.percent === undefined ? "-" : `${usage.context.percent}%`}`,
		native.includes("cache") ? undefined : cacheLabel(usage.promptCache, now),
		`\u03a3${formatTokens(tokens)} ${formatTokens(rate)}/min${native.includes("cost") || usage.cost?.usd === undefined ? "" : ` ${formatDollars(usage.cost.usd)}`}`,
	]
		.filter(Boolean)
		.join(" | ");
