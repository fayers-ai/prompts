// Shares one prompt cache across main sessions with the same prefix on an OpenAI Responses provider.
import { createHash } from "node:crypto";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Item = { role?: string };
type Payload = { input?: Item[]; tools?: unknown; prompt_cache_key?: string };

/** Sends a prompt cache key that hashes the model, system prompt and tools in place of the session id, so a new session reads the cache of an earlier one. */
export function usePrefixCacheKey(pi: ExtensionAPI): void {
	pi.on("before_provider_request", ({ payload }) => {
		const { input, tools, prompt_cache_key: key } = payload as Payload;
		if (!Array.isArray(input) || typeof key !== "string") return undefined;
		const end = input.findIndex((item) => item.role !== "system" && item.role !== "developer");
		const head = end < 0 ? input : input.slice(0, end);
		return { ...(payload as object), prompt_cache_key: createHash("sha256").update(JSON.stringify([(payload as { model?: unknown }).model, head, tools])).digest("hex") };
	});
}
