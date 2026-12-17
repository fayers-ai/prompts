// Keeps pi's cache warming decision mid-run. When idle, keeps the prompt cache warm while a fork run is live, for up to 2 hours after the last request.
// Also compacts a main session with a large context at idle, just before its prompt cache expires: one timer, set at agent_settled, sends a hidden turn that calls compact_now.
// Config: cacheCompactTokens (0 is off) and cacheCompactMinutes (capped at 30) in pi-context/forks.json, from `cache_compact_tokens` and `cache_compact_minutes` under `[session]` in config.toml. Env: PI_CACHE_RETENTION (long means a one hour cache), PI_CONTEXT_CHILD (a delegate never compacts).
// The timer fires at the last request plus k refresh delays, where k covers the minutes. Warm refreshes run until then, and the decision at that slot is stop. Input, turn_start and session_shutdown cancel it.
import { getCacheWarmingDelayMs, getPromptCacheTtlMs } from "@earendil-works/pi-ai";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { detach } from "../core/detached.js";
import { sendContinue } from "../pi-context/continue.ts";
import { installedValue } from "../pi-context/installed.ts";
import { forkRegistry } from "../pi-context/registry.ts";

const MAX_IDLE_MS = 2 * 60 * 60 * 1000;
const MAX_MINUTES = 30;
const COMPACT_NOTE = "The prompt cache expires soon. Call compact_now now with a full summary, then end the turn with no reply text.";
const liveForkCount = (): number => forkRegistry()?.live().length ?? 0;

type Payload = { max_tokens?: number; max_output_tokens?: number; max_completion_tokens?: number; maxOutputTokens?: number; inferenceConfig?: { maxTokens?: number }; generationConfig?: { maxOutputTokens?: number } };

/** Whether a provider payload caps its output at one token, as a cache warm refresh does. */
const isWarmRefresh = (payload: Payload | undefined): boolean =>
	[payload?.max_tokens, payload?.max_output_tokens, payload?.max_completion_tokens, payload?.maxOutputTokens, payload?.inferenceConfig?.maxTokens, payload?.generationConfig?.maxOutputTokens].includes(1);

export default function (pi: ExtensionAPI) {
	let lastRequestAt = Date.now();
	let lastRealRequestAt = Date.now();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let compactAt: number | undefined;
	let delayMs = 0;
	const markRequest = () => {
		lastRequestAt = Date.now();
	};
	const cancel = () => {
		if (timer) clearTimeout(timer);
		timer = compactAt = undefined;
	};
	pi.on("session_start", () => {
		markRequest();
		lastRealRequestAt = Date.now();
	});
	pi.on("turn_end", markRequest);
	pi.on("before_provider_request", (event) => {
		if (!isWarmRefresh(event.payload as Payload)) lastRealRequestAt = Date.now();
	});
	pi.on("input", cancel);
	pi.on("turn_start", cancel);
	pi.on("session_shutdown", cancel);

	pi.on("agent_settled", (_event, ctx) => {
		cancel();
		const minTokens = installedValue("cacheCompactTokens");
		const minutes = installedValue("cacheCompactMinutes");
		if (process.env.PI_CONTEXT_CHILD || typeof minTokens !== "number" || minTokens <= 0 || (ctx.getContextUsage()?.tokens ?? 0) < minTokens) return;
		const ttl = ctx.model && getPromptCacheTtlMs(ctx.model, undefined);
		const delay = ttl ? getCacheWarmingDelayMs(ttl) : undefined;
		if (!delay) return;
		const slots = Math.max(1, Math.floor((Math.min(typeof minutes === "number" ? minutes : 0, MAX_MINUTES) * 60_000) / delay));
		delayMs = delay;
		compactAt = lastRealRequestAt + slots * delay;
		timer = setTimeout(detach(() => {
			timer = compactAt = undefined;
			if (ctx.isIdle() && !ctx.hasPendingMessages()) sendContinue(pi, COMPACT_NOTE);
		}), Math.max(0, compactAt - Date.now()));
		timer.unref?.();
	});

	pi.on("cache_warming_decision", (_event, ctx) => {
		if (!ctx.isIdle()) return undefined;
		if (compactAt !== undefined) return { action: compactAt - Date.now() > delayMs / 2 ? "warm" : "stop" };
		return { action: liveForkCount() && Date.now() - lastRequestAt < MAX_IDLE_MS ? "warm" : "stop" };
	});
}
