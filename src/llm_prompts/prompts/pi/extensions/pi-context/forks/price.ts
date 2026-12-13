import path from "node:path";
import type { ExtensionContext } from "@earendil-works/pi-coding-agent";
import { COLD_CARD, readHandshake, type Role } from "../roles.ts";
import { findModel, tokens } from "../live-view.ts";
import { cacheLeftMs, cacheText, type Run } from "../registry.ts";
import { bytesToTokens, utf8Bytes } from "../tokens.ts";
import { warmMax } from "./settings.ts";
import { canContinue } from "./session.ts";

const PER_MILLION_TOKENS = 1_000_000;

type Price = { input: number; cacheRead: number; cacheWrite: number };
/** The prices of a cold worker's model, or of the session's model for a warm fork. Undefined where the registry does not know them. */
export const priceOf = (ctx: ExtensionContext, model?: string): Price | undefined => (model ? findModel(model, ctx.modelRegistry)?.cost : ctx.model?.cost);

/** The prices of the model a finished run resumes on: a cold worker's, or the one a warm fork's handshake saved. */
export const savedPrice = (ctx: ExtensionContext, run: Run): Price | undefined => {
	const model = run.model ?? (run.files ? readHandshake(path.join(run.files, "handshake.json"))?.model : undefined);
	return model ? priceOf(ctx, model) : undefined;
};

/** Dollars per million tokens of a cache read. A cache read price of 0 means reads bill at the input price. */
const readPrice = (price: Price) => price.cacheRead || price.input;
/** Dollars per million tokens of a cache write. A cache write price of 0 means writes bill at the input price. */
const writePrice = (price: Price) => price.cacheWrite || price.input;

/** Tokens a cold fork starts with, measured: its prompt, the summary and the task. */
const COLD_START_TOKENS = 35_000;
/** Follow-up calls a fork makes after its start, the median per role of a lead session's cold forks. */
const FOLLOW_UP_CALLS = { reader: 10, writer: 20 };
/** The follow-up calls a fork of the given kind is expected to make. */
export const followUpCalls = (writes: boolean) => FOLLOW_UP_CALLS[writes ? "writer" : "reader"];

/** What a fork of `role` costs in dollars over its life, warm on a `context` copy or cold with a summary: the cold side pays a summary call over `context`, then each follow-up call reads the side's context from the cache. Undefined without prices.
 * shortcut: warm assumes main's cache is warm, so a lapsed cache favours cold more than this prices, upgrade when the cache time left is known here. */
export function startCosts(price: Price | undefined, context: number, writes: boolean, measuredCalls?: number): { warm: number; cold: number } | undefined {
	if (!price) return undefined;
	const calls = measuredCalls ?? FOLLOW_UP_CALLS[writes ? "writer" : "reader"];
	const [read, write] = [readPrice(price), writePrice(price)];
	const millionTokensCost = (tokensTimesPrice: number) => tokensTimesPrice / PER_MILLION_TOKENS;
	return {
		warm: millionTokensCost(context * read * (1 + calls)),
		cold: millionTokensCost(context * write + COLD_START_TOKENS * (write + calls * read)),
	};
}

/** What a fresh fork on `model` would pay to start, in dollars. Without `model`, the cheaper of reading a warm copy and writing a cold summary's start; with one, a cold worker reads its stub from the cache and writes its card, duty and task. Undefined without the model's prices. */
export function freshStartCost(ctx: ExtensionContext, role: Role, task: string, model?: string): number | undefined {
	const price = priceOf(ctx, model);
	if (!price) return undefined;
	if (!model) {
		const context = ctx.getContextUsage()?.tokens ?? 0;
		return (Math.min(context * readPrice(price), (context + COLD_START_TOKENS) * writePrice(price))) / PER_MILLION_TOKENS;
	}
	const added = bytesToTokens(utf8Bytes(COLD_CARD + role.duty + task));
	return (COLD_START_TOKENS * readPrice(price) + added * writePrice(price)) / PER_MILLION_TOKENS;
}

/** Lines naming every finished fork `fork_resume` would pick by name, of `role` in `dir`, with at most `WARM_FORK_MAX_TOKENS` of context, whose prompt cache is still warm and whose context costs less to read from the cache, at its own model's price, than `freshCost`, newest first, each with its context size and cache time left, or undefined. */
export function cachedHint(runs: Run[], role: string, dir: string, priceOfRun: (run: Run) => Price | undefined, freshCost: number | undefined, now = Date.now()): string | undefined {
	if (freshCost === undefined) return undefined;
	const picked = new Map(runs.filter(canContinue).map((run) => [run.name, run]));
	const cached = [...picked.values()].filter((run) => {
		const price = priceOfRun(run);
		return run.role === role && (run.target ?? run.cwd) === dir && (run.context ?? 0) <= warmMax() && (cacheLeftMs(run, now) ?? 0) > 0 && price !== undefined && ((run.context ?? 0) * readPrice(price)) / PER_MILLION_TOKENS < freshCost;
	});
	if (!cached.length) return undefined;
	const lines = cached.sort((a, b) => (b.lastRequestAt ?? 0) - (a.lastRequestAt ?? 0)).map((run) => `fork ${run.name}: ${tokens(run.context ?? 0)} ctx, ${cacheText(cacheLeftMs(run, now) ?? 0)} left`);
	return [...lines, "fork_resume({name, task}) is cheaper than a fresh fork"].join("\n");
}

