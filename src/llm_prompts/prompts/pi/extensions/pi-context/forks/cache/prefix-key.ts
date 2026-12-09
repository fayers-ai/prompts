// Shares one prompt cache across main sessions with the same prefix on an OpenAI Responses provider, and warms each prefix once while it stays cached.
import { createHash } from "node:crypto";
import fs from "node:fs";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { stateDir } from "../../state/dir.ts";
import { warmMark } from "./cache-life.ts";
import { lockStub, unlockStub } from "./stub-lock.ts";

type Item = { role?: string };
type Payload = { input?: Item[]; tools?: unknown; prompt_cache_key?: string };

/** The smallest output a warm-up request may ask for. */
const WARM_OUTPUT_TOKENS = 16;
/** The API of a virtual model, which routes each request to a model the warm-up cannot name. */
const VIRTUAL_API = "pi-virtual";

/** Sends a prompt cache key that hashes the model, system prompt and tools in place of the session id, so a new session reads the cache of an earlier one. The first request of a prefix not used within `CACHE_LIFE_MS` also sends a warm-up request that ends at the system prompt and tools, which a later session reads whatever its first message, and marks the prefix warm once it succeeds. */
export function usePrefixCacheKey(pi: ExtensionAPI): void {
	pi.on("before_provider_request", ({ payload }, ctx) => {
		const { input, tools, prompt_cache_key: key } = payload as Payload;
		if (!Array.isArray(input) || typeof key !== "string") return undefined;
		const end = input.findIndex((item) => item.role !== "system" && item.role !== "developer");
		const head = end < 0 ? input : input.slice(0, end);
		const shared = createHash("sha256").update(JSON.stringify([(payload as { model?: unknown }).model, head, tools])).digest("hex");
		const sent = { ...(payload as object), prompt_cache_key: shared };
		const mark = stateDir(undefined, "prefix-warm", shared);
		const model = ctx.model;
		const token = head.length && model && model.api !== VIRTUAL_API && !warmMark(mark) ? lockStub(`${mark}.lock`) : undefined;
		if (model && token) {
			/** Sends the main request's fields, cut to the prefix, or skips a route where pi drops the output limit, which would bill a full reply. */
			const onPayload = (built: unknown) => {
				const limit = (built as { max_output_tokens?: number }).max_output_tokens;
				if (!limit) throw new Error("this route sends no output limit");
				return { ...sent, input: head, max_output_tokens: limit };
			};
			ctx.modelRegistry
				.streamSimple(model, { messages: [] }, { maxTokens: WARM_OUTPUT_TOKENS, onPayload })
				.result()
				.then(({ stopReason, usage }) => {
					if (stopReason === "error" || stopReason === "aborted") return;
					fs.writeFileSync(mark, "");
					pi.appendUsage({ kind: "cache_warm", provider: model.provider, model: model.id, usage, note: "session prefix" });
				})
				.catch(() => undefined)
				.finally(() => unlockStub(`${mark}.lock`, token));
		}
		return sent;
	});
}
