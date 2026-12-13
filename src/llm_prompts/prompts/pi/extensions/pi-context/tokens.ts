import { installedOr } from "./installed.ts";

/** Bytes per token for token estimates. Install writes `size/limits.py`'s `BYTES_PER_TOKEN` to `forks.json`, and this fallback must equal it. */
export const BYTES_PER_TOKEN = 2.5;

let cached: number | undefined;
/** The installed bytes-per-token ratio, read once per process. */
export const bytesPerToken = (): number => (cached ??= installedOr("bytesPerToken", BYTES_PER_TOKEN));
/** The UTF-8 size of `text` in bytes. */
export const utf8Bytes = (text: string): number => Buffer.byteLength(text, "utf8");
/** The estimated token count of `bytes` UTF-8 bytes. */
export const bytesToTokens = (bytes: number): number => Math.ceil(bytes / bytesPerToken());
/** The token count of one usage record: its `totalTokens`, else the sum of its parts. */
export const usageTokens = (usage: { totalTokens?: number; input?: number; output?: number; cacheRead?: number; cacheWrite?: number }): number =>
	usage.totalTokens || (usage.input ?? 0) + (usage.output ?? 0) + (usage.cacheRead ?? 0) + (usage.cacheWrite ?? 0);
