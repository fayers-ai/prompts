import type { Usage } from "@earendil-works/pi-ai";
import { buildSessionContext, type ExtensionAPI, type ExtensionContext, generateSummaryWithUsage, getAgentDir, type SessionEntry } from "@earendil-works/pi-coding-agent";
import { checkReadMcp, type ReadMcp } from "../roles.ts";
import type { ForkLimits } from "../cap.ts";
import { afkActive, afkScaled } from "../afk-state.ts";
import { afkScaled as scaled } from "../../core/afk/notice.js";
import { installedOr, installedValue } from "../installed.ts";

export const WARM_FORK_MAX_TOKENS = 60_000;
export const warmMax = () => installedOr("warmForkMaxTokens", WARM_FORK_MAX_TOKENS);
export const idleResumeMax = () => warmMax() * 0.4;
export const trimContext = () => warmMax() * 0.8;
/** A fork given a new task past this many tokens of context is asked to rewind its earlier tasks first. */
export const resumeRewind = () => installedOr("resumeRewindTokens", 48_000);

export type Summarize = (ctx: ExtensionContext, entries: SessionEntry[], onUsage?: (usage: Usage) => void) => Promise<string>;

/** The file in a fork's run directory that holds the usage of the summary call it started with. */
export const SUMMARY_USAGE_FILE = "summary-usage.json";

/** Summarises the session entries with main's model, and passes the call's usage to `onUsage`. */
export const summarizeSession: Summarize = async (ctx, entries, onUsage) => {
	const { model } = ctx;
	if (!model) throw new Error("Cannot summarize without a model.");
	const { text, usage } = await generateSummaryWithUsage(buildSessionContext(entries).messages, model, undefined, undefined, undefined, undefined, undefined, undefined, undefined, (model, context, options) => ctx.modelRegistry.streamSimple(model, context, options));
	if (usage) onUsage?.(usage);
	return text;
};

export function coldLabel(name: string, model: string, resolved: string): string {
	return `cold worker ${name} on ${model === resolved ? model : `${model} = ${resolved}`} (no shared context)`;
}

export const FINISHED_MARK = "finished";
export const STUB_SUFFIX = 'That is all the shared context. Once you have read it, call reply with {"outcome":"done","ref":""} and stop. Your specific task arrives next.';
/** The conversation a queued fork was called with, kept in its files so a resume starts it from that point. */
export const QUEUED_ENTRIES = "queued-entries.json";

const DEFAULT_MAX_LIVE = 10, DEFAULT_MAX_READERS = 10, DEFAULT_MAX_WORK = 3;

/** Whether a warm fork runs its MCP calls in main: unless `mcpProxy` is false, and, when it is unset, not after a reload, because main runs no MCP call until it next runs a tool. */
export const proxiesMcp = (mcpProxy: boolean | undefined, reloaded = false) => mcpProxy ?? !reloaded;

type ForkSettings = { mcpProxy?: boolean; privateNames?: string; readMcp?: unknown } & ForkLimits;

/** The `llmPrompts.forks` object of pi's settings. */
const rawForkSettings = (pi: ExtensionAPI) => ((pi.getSettings?.() as { llmPrompts?: { forks?: object } } | undefined)?.llmPrompts?.forks ?? {}) as ForkSettings;

/** The most writer and team forks, and the most forks of a role that does not write, that run at once, scaled by `afkFactor` of the installed `pi-context/forks.json` while a session is AFK: `maxLive` and `maxReaders` of that file when each is a positive integer, else the default. */
export const maxLive = (agentDir = getAgentDir()) => afkScaled(installedLimit("maxLive", DEFAULT_MAX_LIVE, agentDir), installedValue("afkFactor", agentDir), agentDir);
export const maxReaders = (agentDir = getAgentDir()) => afkScaled(installedLimit("maxReaders", DEFAULT_MAX_READERS, agentDir), installedValue("afkFactor", agentDir), agentDir);

/** The most user asks in progress at once in session `sessionId` in `cwd`: `maxWork` for `cwd` of the installed `pi-context/forks.json`, scaled by `afkFactor` while that session is AFK, when it is a positive integer, else the default. */
export const maxWork = (agentDir = getAgentDir(), cwd?: string, sessionId?: string) => scaled(installedLimit("maxWork", DEFAULT_MAX_WORK, agentDir, cwd), installedValue("afkFactor", agentDir), sessionId !== undefined && afkActive(agentDir, sessionId));

function installedLimit(key: string, fallback: number, agentDir: string, cwd?: string): number {
	const limit = installedValue(key, agentDir, cwd);
	return Number.isInteger(limit) && (limit as number) > 0 ? (limit as number) : fallback;
}

export function forkSettings(pi: ExtensionAPI, ctx?: ExtensionContext): { mcpProxy?: boolean; privateNames?: string; readMcp: ReadMcp[] } & ForkLimits {
	const forks = rawForkSettings(pi);
	const { valid, dropped } = checkReadMcp(forks.readMcp);
	const warning = `pi-context: dropped invalid llmPrompts.forks.readMcp entries: ${JSON.stringify(dropped)}`;
	if (dropped.length && ctx?.hasUI) ctx.ui.notify(warning, "warning");
	else if (dropped.length) process.stderr.write(`${warning}\n`);
	return { ...forks, readMcp: valid };
}

/** Archives the full session outside the usage store and retains only the delegate's entries for accounting. */
