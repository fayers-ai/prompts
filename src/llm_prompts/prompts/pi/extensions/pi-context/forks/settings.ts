import type { Usage } from "@earendil-works/pi-ai";
import { buildSessionContext, type ExtensionAPI, type ExtensionContext, generateSummaryWithUsage, getAgentDir, type SessionEntry } from "@earendil-works/pi-coding-agent";
import { checkReadMcp, type ReadMcp } from "../roles.ts";
import { FORK_THREADS, type ForkLimits } from "../cap.ts";
import { afkActive, afkScaled } from "../afk-state.ts";
import { installedSetting, installedValue, settingDefault } from "../installed.ts";

export const warmMax = () => installedSetting("warmForkMaxTokens");
export const idleResumeMax = () => warmMax() * 0.4;
export const trimContext = () => warmMax() * 0.8;
/** A fork given a new task past this many tokens of context is asked to rewind its earlier tasks first. */
export const resumeRewind = () => installedSetting("resumeRewindTokens");

export type Summarize = (ctx: ExtensionContext, entries: readonly SessionEntry[], onUsage?: (usage: Usage) => void) => Promise<string>;

/** The file in a fork's run directory that holds the usage of the summary call it started with. */
export const SUMMARY_USAGE_FILE = "summary-usage.json";

/** Summarises the session entries with main's model, and passes the call's usage to `onUsage`. */
export const summarizeSession: Summarize = async (ctx, entries, onUsage) => {
	const { model } = ctx;
	if (!model) throw new Error("Cannot summarize without a model.");
	const { text, usage } = await generateSummaryWithUsage(buildSessionContext(entries as SessionEntry[]).messages, model, undefined, undefined, undefined, undefined, undefined, undefined, undefined, (model, context, options) => ctx.modelRegistry.streamSimple(model, context, options));
	if (usage) onUsage?.(usage);
	return text;
};

export function coldLabel(name: string, model: string, resolved: string): string {
	return `cold worker ${name} on ${model === resolved ? model : `${model} = ${resolved}`} (no shared context)`;
}

export const FINISHED_MARK = "finished";
/** The conversation a queued fork was called with, kept in its files so a resume starts it from that point. */
export const QUEUED_ENTRIES = "queued-entries.json";

/** Whether a warm fork runs its MCP calls in main: unless `mcpProxy` is false, and, when it is unset, not after a reload, because main runs no MCP call until it next runs a tool. */
export const proxiesMcp = (mcpProxy: boolean | undefined, reloaded = false) => mcpProxy ?? !reloaded;

type ForkSettings = { mcpProxy?: boolean; privateNames?: string; readMcp?: unknown; threads?: number } & ForkLimits;

/** The `llmPrompts.forks` object of pi's settings. */
const rawForkSettings = (pi: ExtensionAPI) => ((pi.getSettings?.() as { llmPrompts?: { forks?: object } } | undefined)?.llmPrompts?.forks ?? {}) as ForkSettings;

/** The most writer and team forks, and the most forks of a role that does not write, that run at once, scaled by `afkFactor` of the installed `pi-context/forks.json` while a session is AFK: `maxLive` and `maxReaders` of that file when each is a positive integer, else the default. */
export const maxLive = (agentDir = getAgentDir()) => afkScaled(installedLimit("maxLive", settingDefault("maxLive"), agentDir), installedValue("afkFactor", agentDir), agentDir);
export const maxReaders = (agentDir = getAgentDir()) => afkScaled(installedLimit("maxReaders", settingDefault("maxReaders"), agentDir), installedValue("afkFactor", agentDir), agentDir);

/** The most user asks in progress at once in session `sessionId` in `cwd`: `maxWork` for `cwd` of the installed `pi-context/forks.json`, or `afkMaxWork` while that session is AFK, when each is a positive integer, else the default. */
export const maxWork = (agentDir = getAgentDir(), cwd?: string, sessionId?: string) => sessionId !== undefined && afkActive(agentDir, sessionId) ? installedLimit("afkMaxWork", settingDefault("afkMaxWork"), agentDir) : installedLimit("maxWork", settingDefault("maxWork"), agentDir, cwd);

/** The most pinned asks that wait on the user at once in session `sessionId`: `maxPendingAsks` of the installed `pi-context/forks.json`, or `afkMaxPendingAsks` while that session is AFK, when each is a positive integer, else the default. */
export const maxPendingAsks = (agentDir = getAgentDir(), sessionId?: string) => installedLimit(sessionId !== undefined && afkActive(agentDir, sessionId) ? "afkMaxPendingAsks" : "maxPendingAsks", settingDefault(sessionId !== undefined && afkActive(agentDir, sessionId) ? "afkMaxPendingAsks" : "maxPendingAsks"), agentDir);

function installedLimit(key: string, fallback: number, agentDir: string, cwd?: string): number {
	const limit = installedValue(key, agentDir, cwd);
	return Number.isInteger(limit) && (limit as number) > 0 ? (limit as number) : fallback;
}

export function forkSettings(pi: ExtensionAPI, ctx?: ExtensionContext): { mcpProxy?: boolean; privateNames?: string; readMcp: ReadMcp[]; threads?: number } & ForkLimits {
	const forks = rawForkSettings(pi);
	const { valid, dropped } = checkReadMcp(forks.readMcp);
	const warning = `pi-context: dropped invalid llmPrompts.forks.readMcp entries: ${JSON.stringify(dropped)}`;
	if (dropped.length && ctx?.hasUI) ctx.ui.notify(warning, "warning");
	else if (dropped.length) process.stderr.write(`${warning}\n`);
	return { ...forks, threads: Number.isInteger(forks.threads) && (forks.threads as number) > 0 ? forks.threads : FORK_THREADS, readMcp: valid };
}

/** Archives the full session outside the usage store and retains only the delegate's entries for accounting. */

/** The most queued asks that discovery adds for issues: `maxDiscovered` of the installed `pi-context/forks.json`, where 0 turns it off. */
export const maxDiscovered = (agentDir = getAgentDir()) => {
	const value = installedValue("maxDiscovered", agentDir);
	return Number.isInteger(value) && (value as number) >= 0 ? (value as number) : settingDefault("maxDiscovered");
};
