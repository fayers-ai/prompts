// The prompt cache hit rate of a session: the total over every assistant reply, and the latest reply's.

type Usage = { input?: number; cacheRead?: number; cacheWrite?: number };
type Entry = { type?: string; message?: { role?: string; usage?: Usage } };

/** Percentages of prompt tokens read from the cache, or undefined where no reply had prompt tokens. */
export type CacheRates = { total?: number; latest?: number };

const promptTokens = ({ input = 0, cacheRead = 0, cacheWrite = 0 }: Usage): number => input + cacheRead + cacheWrite;

export function cacheRates(entries: readonly Entry[]): CacheRates {
	let [read, prompt, latest]: [number, number, number | undefined] = [0, 0, undefined];
	for (const entry of entries) {
		const usage = entry.type === "message" && entry.message?.role === "assistant" ? entry.message.usage : undefined;
		if (!usage) continue;
		const tokens = promptTokens(usage);
		read += usage.cacheRead ?? 0;
		prompt += tokens;
		latest = tokens > 0 ? ((usage.cacheRead ?? 0) / tokens) * 100 : undefined;
	}
	return { total: prompt > 0 ? (read / prompt) * 100 : undefined, latest };
}

const CACHE_GLYPH = "\u{f01bc}";
const percent = (rate: number): string => `${Math.round(rate)}%`;

/** The footer segment, empty before the first reply with prompt tokens. It leaves out an undefined latest rate. */
export function formatCacheRates({ total, latest }: CacheRates = {}): string {
	if (total === undefined) return "";
	return ` ${CACHE_GLYPH}\u03a3${percent(total)}${latest === undefined ? "" : ` ${percent(latest)}`}`;
}
