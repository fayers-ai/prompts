// Tracks token rates over a recent window and words the pace note: the session tree's token rate and the time left before the context limit.
const MS_PER_MINUTE = 60_000;
const RATE_WINDOW_MINUTES = 5;
const SIGMA_MIN_GAP_MS = 10 * MS_PER_MINUTE;
const SIGMA_CHANGE = 0.5;
const REARM_DROP = 0.1;
const TOKENS_PER_K = 1000;
const TOKENS_PER_M = 1_000_000;

export const PACE_EVENT = "llm-prompts:pace";
export const DEFAULT_PACE_MINUTES = [15, 5];

export type PaceSample = { at: number; sigmaPerMin: number; contextTokens: number; contextPerMin: number; contextWindow: number };
export type PaceState = { fired: Set<number>; peak: number; sigmaShown?: number; sigmaShownAt: number };

export const newPaceState = (): PaceState => ({ fired: new Set(), peak: 0, sigmaShownAt: -Infinity });

export function trackRate(history: { at: number; tokens: number }[], at: number, tokens: number): number {
	history.push({ at, tokens });
	while (history[0].at < at - RATE_WINDOW_MINUTES * MS_PER_MINUTE) history.shift();
	const minutes = (at - history[0].at) / MS_PER_MINUTE;
	return minutes > 0 ? Math.max(0, Math.round((tokens - history[0].tokens) / minutes)) : 0;
}

/** Like trackRate, but a drop in tokens, such as a compaction or rewind, starts the history over. */
export function trackGrowth(history: { at: number; tokens: number }[], at: number, tokens: number): number {
	if (tokens < (history.at(-1)?.tokens ?? 0)) history.length = 0;
	return trackRate(history, at, tokens);
}

function tokensText(tokens: number): string {
	if (tokens < TOKENS_PER_K) return String(tokens);
	return tokens < TOKENS_PER_M ? `${Math.round(tokens / TOKENS_PER_K)}K` : `${(tokens / TOKENS_PER_M).toFixed(1)}M`;
}

function sigmaPart(state: PaceState, { sigmaPerMin }: PaceSample, now: number): string | undefined {
	const was = state.sigmaShown;
	if (!was) {
		state.sigmaShown = sigmaPerMin || undefined;
		return;
	}
	if (!sigmaPerMin || Math.abs(sigmaPerMin - was) / was < SIGMA_CHANGE || now - state.sigmaShownAt < SIGMA_MIN_GAP_MS) return;
	state.sigmaShown = sigmaPerMin;
	state.sigmaShownAt = now;
	return `\u03a3 ${tokensText(sigmaPerMin)} tokens/min (was ${tokensText(was)}).`;
}

function contextPart(state: PaceState, sample: PaceSample, limit: number, bands: number[]): string | undefined {
	const { contextTokens, contextPerMin } = sample;
	if (contextTokens <= state.peak * (1 - REARM_DROP)) {
		state.fired.clear();
		state.peak = contextTokens;
	} else state.peak = Math.max(state.peak, contextTokens);
	if (contextPerMin <= 0) return;
	const eta = Math.max(0, (limit - contextTokens) / contextPerMin);
	const crossed = bands.filter((band) => eta <= band && !state.fired.has(band));
	for (const band of crossed) state.fired.add(band);
	if (!crossed.length) return;
	return `Context ${tokensText(contextTokens)}, +${tokensText(contextPerMin)}/min: limit ${tokensText(limit)} in ~${Math.ceil(eta)} min.`;
}

/** The note for this sample, or undefined when no part's trigger fired. */
export function paceNote(state: PaceState, sample: PaceSample, limit: number, now: number, bands = DEFAULT_PACE_MINUTES): string | undefined {
	const parts = [sigmaPart(state, sample, now), contextPart(state, sample, limit, bands)].filter(Boolean);
	if (!parts.length) return;
	return `[pace] ${parts.join(" ")} Rewind finished detours now, or compact_now at the next task boundary.`;
}
