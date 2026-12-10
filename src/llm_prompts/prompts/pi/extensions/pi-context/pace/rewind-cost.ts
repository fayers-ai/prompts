// Prices a checkpoint rewind against carrying the work it folds: the cache writes the summary request pays against the cache reads each expected later request saves.
import { calculateCost, type Api, type Model, type Usage } from "@earendil-works/pi-ai";
import type { ExtensionContext } from "@earendil-works/pi-coding-agent";
import { foldRegion, sentText, textTokens, type Entry, type Projected } from "./growth.ts";

/**
 * Cost invariant, at the active model's effective prices: a rewind pays once the run's tokens beyond the summary, read from cache by each expected later request,
 * outweigh writing the summary, generating it where it is not written yet, and writing again what the rewind does not keep in cache: the messages it keeps after its target,
 * such as fork results, and, once the cache at the target is cold, every message before the target too.
 */
export const EXPECTED_REMAINING_REQUESTS = 20;
export const SUMMARY_TOKENS = 1_000;
/** The content blocks the provider looks back from a request's last cache point for an earlier cache entry. */
export const CACHE_LOOKBACK_BLOCKS = 20;
const CACHE_TTL_SECONDS = { short: 300, long: 3600 };

const price = (model: Model<Api>, usage: Partial<Usage>) =>
	calculateCost(model, { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, ...usage, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } }).total;

/** Bedrock models that pi gives cache points, as its own `supportsPromptCaching` decides: Claude 3.5 Haiku, 3.7 Sonnet, 4.x and 5. */
const BEDROCK_CACHE_POINT_MODEL = /fable-5|opus-5|sonnet-5|haiku-5|-4-|claude-3-7-sonnet|claude-3-5-haiku/;

/** Whether pi asks this model for one hour cache writes under long retention: always on Anthropic unless its compat turns it off, and on Bedrock only for the models that get cache points, which a model with no Claude name gets when AWS_BEDROCK_FORCE_CACHE is 1, in the provider's env or the process env. */
export function requestsOneHourWrites(model: Model<Api>, longRetention: boolean, forceCache: boolean): boolean {
	if (!longRetention) return false;
	if (model.api === "anthropic-messages") return (model.compat as { supportsLongCacheRetention?: boolean } | undefined)?.supportsLongCacheRetention !== false;
	const names = [model.id, model.name].map((name) => name?.toLowerCase().replace(/[\s_.:]+/g, "-") ?? "");
	if (model.api !== "bedrock-converse-stream") return false;
	return names.some((name) => name.includes("claude")) ? names.some((name) => BEDROCK_CACHE_POINT_MODEL.test(name)) : forceCache;
}

/** AWS_BEDROCK_FORCE_CACHE as pi's Bedrock provider reads it: the model provider's own env from `auth.json` first, then the process env. */
export async function bedrockForcesCache(ctx: ExtensionContext, model: Model<Api>): Promise<boolean> {
	const auth = await ctx.modelRegistry.getApiKeyAndHeaders(model);
	return ((auth.ok ? auth.env?.AWS_BEDROCK_FORCE_CACHE : undefined) || process.env.AWS_BEDROCK_FORCE_CACHE) === "1";
}

/** The usage of the summary request, classified as pi does: a model that prices cache writes writes them, and any other model bills the fresh tokens as input. */
function summaryUsage(model: Model<Api>, written: number, output: number, oneHour: boolean): Partial<Usage> {
	if (!(model.cost.cacheWrite > 0)) return { input: written, output };
	return { cacheWrite: written, cacheWrite1h: oneHour ? written : 0, output };
}

/** What a rewind to the entry at `index` leaves after it: the messages a fold keeps, such as user messages, fork results and sent reply text, and the tokens before and after the target. */
export function rewindShape(entries: Projected[], index: number) {
	const region = foldRegion(entries, index);
	const stays = entries.slice(index + 1).filter((entry) => !region.includes(entry));
	const keptContents = [...stays.flatMap((entry) => entry.messages.map((message) => message.content)), ...region.map(sentText).filter(Boolean)];
	const before = textTokens(...entries.slice(0, index + 1).flatMap((entry) => entry.messages.map((message) => message.content)));
	return { kept: textTokens(...keptContents), keptMessages: keptContents.length, before, anchor: entries[index]?.sourceEntry };
}

/** Whether the cache entry at the rewind target is gone, so the request after the rewind writes everything before the target again: the request after the target wrote it and no later request reads it, so it lapses one cache lifetime after the target, and the provider finds it only within its lookback from the new last cache point. */
export function targetCold(anchor: Entry | undefined, keptMessages: number, oneHour: boolean, now = Date.now()): boolean {
	const written = anchor?.timestamp ? Date.parse(anchor.timestamp) : Number.NaN;
	const age = (now - written) / 1000;
	return keptMessages + 2 > CACHE_LOOKBACK_BLOCKS || age > CACHE_TTL_SECONDS[oneHour ? "long" : "short"];
}

export type Rewind = { run: number; shape: ReturnType<typeof rewindShape>; context: number; summary: number; output: number };

/** Prices through pi's `calculateCost`, so the context-size tier and the one hour cache-write rate apply. `carry` is what the run's tokens beyond the summary cost the expected later requests, `rewrite` what the summary request pays over reading its prefix, and `written` the tokens it writes. */
export function rewindCosts(model: Model<Api>, rewind: Rewind, longRetention: boolean, forceCache: boolean) {
	const { run, shape, summary, output } = rewind;
	const oneHour = requestsOneHourWrites(model, longRetention, forceCache);
	const cold = targetCold(shape.anchor, shape.keptMessages, oneHour);
	const context = Math.max(rewind.context, run + shape.kept + shape.before);
	const carried = Math.max(run - summary, 0);
	const carry = EXPECTED_REMAINING_REQUESTS * (price(model, { cacheRead: context }) - price(model, { cacheRead: context - carried }));
	const rest = context - run;
	const rewritten = Math.min(shape.kept + (cold ? shape.before : 0), rest);
	const rewrite = price(model, { cacheRead: rest - rewritten, ...summaryUsage(model, summary + rewritten, output, oneHour) }) - price(model, { cacheRead: rest });
	return { carry, rewrite, written: summary + rewritten, cold };
}
