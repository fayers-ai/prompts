// Holds a fork's first request while another fork with the same prompt prefix is still on its first one, for up to WARMUP_MS, so the prefix is written to the cache once: fresh cold workers keyed by their prefix, and resumed forks keyed by a hash of the system prompt and tools they send.
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { LEAD_PREFIX_FILE, STUB_PREFIX_FILE } from "../../bridge.ts";

export const WARMUP_MS = 60_000;
const warming = new Map<string, Promise<void>>();

/** Waits up to `WARMUP_MS` for the fork with the same prompt prefix `key` that is still on its first request, so this one reads its cache. Without one, this fork leads: the returned function ends its first request. */
export async function warmUp(key: string, onWait?: (waiting: boolean) => void, signal?: AbortSignal): Promise<() => void> {
	const leader = warming.get(key);
	if (!leader) {
		let release!: () => void;
		const first = new Promise<void>((resolve) => (release = resolve));
		warming.set(key, first);
		return () => {
			if (warming.get(key) === first) warming.delete(key);
			release();
		};
	}
	onWait?.(true);
	let timer: ReturnType<typeof setTimeout> | undefined;
	await Promise.race([leader, new Promise<void>((resolve) => {
		timer = setTimeout(resolve, WARMUP_MS);
		signal?.addEventListener("abort", () => resolve(), { once: true });
	})]);
	clearTimeout(timer);
	if (warming.get(key) === leader) warming.delete(key);
	onWait?.(false);
	return () => undefined;
}

const fieldOf = (files: string, name: string, read: (json: Record<string, unknown>) => unknown): string | undefined => {
	try {
		const value = read(JSON.parse(fs.readFileSync(path.join(files, name), "utf8")));
		return value === undefined ? undefined : typeof value === "string" ? value : JSON.stringify(value);
	} catch {
		return undefined;
	}
};

/** The prompt cache key the session in run directory `files` sends: a cold worker's own, else main's from its lead prefix. */
export const cacheKeyOf = (files: string): string | undefined => fieldOf(files, "handshake.json", (json) => json.cacheKey) ?? fieldOf(files, LEAD_PREFIX_FILE, (json) => json.prompt_cache_key);

/** The warm-up key of a fork resuming in run directory `files`: a hash of the system prompt and tools it sends, main's lead prefix for a warm fork, and for a cold one its stub's prefix, else the session it copied. */
export const resumeKey = (files: string, cold: boolean): string | undefined => {
	const prefix = ({ system, tools, toolConfig }: Record<string, unknown>) => (system ?? tools ?? toolConfig) === undefined ? undefined : [system, tools, toolConfig];
	const key = cold ? (fieldOf(files, STUB_PREFIX_FILE, prefix) ?? fieldOf(files, "handshake.json", (json) => json.cacheKey)) : fieldOf(files, LEAD_PREFIX_FILE, prefix);
	return key === undefined ? undefined : createHash("sha256").update(JSON.stringify(["resume", cold, key])).digest("hex");
};

/** The warm-up key of a fresh cold worker: the inputs of its prompt prefix. Its directory is left out, as the prompt names none. */
export const coldKey = (model: string, role: string, skills: unknown, route: unknown): string => JSON.stringify([model, role, skills, route]);
