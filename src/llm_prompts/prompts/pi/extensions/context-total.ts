// Shows billed tokens and cost for the session and its forks in the footer, and live context size in /context-total.
// Samples the rates every interval in the terminal UI, footer on or off, and emits the "llm-prompts:pace" event with them for checkpoint's pace note. The footer flag gates only the status line.
// Commands: /context-total [footer on|off]
// Config: context-total.json keys footer, intervalSeconds
import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI, ExtensionCommandContext, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { coldSessionFilesOf, forkRegistry, isLive, type Run } from "./pi-context/registry.ts";
import { detach } from "./core/detached.js";
import { entriesOf } from "./pi-context/branch.ts";
import { bytesToTokens, usageTokens, utf8Bytes } from "./pi-context/tokens.ts";
import { membersOf } from "./pi-context/live-view.ts";
import { cacheRates, type CacheRates } from "./pi-context/usage/cache-rate.ts";
import { PACE_EVENT, trackGrowth, type PaceSample } from "./pi-context/pace/note.ts";
import { RUN_TYPE, RunSaves, cachedRunEntries, pruneRunEntries, savedRuns } from "./pi-context/run-saves.ts";
import { formatDollars, formatTokens, trackRate } from "./core/status.js";

export { trackRate };

const SCANS = Symbol.for("llm-prompts.context-total-scans");
const MESSAGE_LINE_START = '{"type":"message"';
const CONFIG_FILE = "context-total.json";
const STATUS_KEY = "context-total";
const VARIABLE_EVENT = "zentui:variable";
const CAPABILITY_EVENT = "zentui:variable-capability";
const CONTEXT_VARIABLE = "llm-prompts/context-total:ctx";
const COST_VARIABLE = "llm-prompts/context-total:cost";
const DEFAULT_INTERVAL_SECONDS = 5;
const MIN_INTERVAL_SECONDS = 2;
const MS_PER_SECOND = 1000;
const INTERESTING_LINE = /"usage":|"role":"assistant"|"type":"compaction"|"type":"model_change"/;

type Usage = { input: number; output: number; cacheRead: number; cacheWrite: number; totalTokens?: number; cost?: { total?: number } };
export type UsageTotals = { tokens: number; cost: number };
type ContextUsage = { tokens: number | null; contextWindow: number; percent: number | null };
type Entry = {
	type?: string;
	timestamp?: string;
	provider?: string;
	modelId?: string;
	usage?: Usage;
	message?: { role?: string; provider?: string; model?: string; stopReason?: string; usage?: Usage };
};

export type Child = {
	sessionId: string;
	sessionPath: string;
	earlierPaths?: string[];
	label: string;
	definition: string;
	done: boolean;
	usage?: ContextUsage;
	/** Cost before this time belongs to another session, as in a fork's seed. */
	since?: number;
	/** The run's latest start, which a resume moves. */
	startedAt?: number;
};

export type Scan = {
	ownerId: string;
	since?: number;
	offset: number;
	usageTokens: number;
	trailingBytes: number;
	usage: UsageTotals;
	compacted: boolean;
	partial: boolean;
	/** Read after its run finished, so its file no longer changes. */
	final?: boolean;
	children: Map<string, Child>;
	provider?: string;
	modelId?: string;
};

export type LeadTracker = { sessionId?: string; index: number; scan: Scan };

export type NodeState = "live" | "finished";

export type Node = {
	sessionId: string;
	label: string;
	definition: string;
	state: NodeState;
	tokens: number | null;
	contextWindow?: number;
	percent: number | null;
};

export type Sample = { nodes: Node[]; partial: boolean; session: UsageTotals; tree: UsageTotals; cache?: CacheRates };

export type SampleOptions = {
	windowOf?: (provider: string, modelId: string) => number | undefined;
};

export function createScan(ownerId: string, since?: number): Scan {
	return { ownerId, since, offset: 0, usageTokens: 0, trailingBytes: 0, usage: { tokens: 0, cost: 0 }, compacted: false, partial: false, children: new Map() };
}

function resetScan(scan: Scan): void {
	Object.assign(scan, createScan(scan.ownerId, scan.since));
}

function validUsage(message: NonNullable<Entry["message"]>): number {
	if (message.role !== "assistant" || message.stopReason === "aborted" || message.stopReason === "error" || !message.usage) return 0;
	return usageTokens(message.usage);
}

function addUsage(scan: Scan, usage: Usage | undefined): void {
	if (!usage) return;
	scan.usage.tokens += usageTokens(usage);
	scan.usage.cost += usage.cost?.total ?? 0;
}

export function scanUsage(scan: Scan): UsageTotals {
	return { ...scan.usage };
}

export function feedEntry(scan: Scan, entry: Entry, size: number): void {
	if (!scan.since || !entry.timestamp || Date.parse(entry.timestamp) >= scan.since) addUsage(scan, entry.type === "message" ? entry.message?.usage : entry.usage);
	if (entry.type === "model_change") {
		scan.provider = entry.provider;
		scan.modelId = entry.modelId;
	}
	if (entry.type === "compaction") {
		scan.compacted = true;
		scan.usageTokens = 0;
		scan.trailingBytes = 0;
	} else if (entry.type === "message" && entry.message) {
		const tokens = validUsage(entry.message);
		if (tokens > 0) {
			scan.usageTokens = tokens;
			scan.trailingBytes = 0;
			scan.compacted = false;
			scan.provider = entry.message.provider ?? scan.provider;
			scan.modelId = entry.message.model ?? scan.modelId;
		} else {
			scan.trailingBytes += size;
		}
	}
}

export function listChildren(scan: Scan): Child[] {
	return [...scan.children.values()].map((child) => ({ ...child }));
}

export function feedLine(scan: Scan, line: string): void {
	if (!INTERESTING_LINE.test(line)) {
		if (line.startsWith(MESSAGE_LINE_START)) scan.trailingBytes += utf8Bytes(line);
		return;
	}
	try {
		feedEntry(scan, JSON.parse(line) as Entry, utf8Bytes(line));
	} catch {
		scan.partial = true;
	}
}

export function scanTokens(scan: Scan): number | null {
	return scan.compacted || scan.offset === 0 ? null : scan.usageTokens + bytesToTokens(scan.trailingBytes);
}

export async function readNew(scan: Scan, file: string): Promise<void> {
	const { size } = await fs.promises.stat(file);
	if (size < scan.offset) resetScan(scan);
	if (size === scan.offset) return;
	const handle = await fs.promises.open(file, "r");
	try {
		const buffer = Buffer.alloc(size - scan.offset);
		await handle.read(buffer, 0, buffer.length, scan.offset);
		const end = buffer.lastIndexOf(10) + 1;
		scan.offset += end;
		for (const line of buffer.subarray(0, end).toString("utf8").split("\n")) feedLine(scan, line);
	} finally {
		await handle.close();
	}
}

export function createLeadTracker(): LeadTracker {
	return { index: 0, scan: createScan("") };
}

export function syncLead(tracker: LeadTracker, sessionId: string, entries: readonly Entry[]): Scan {
	if (tracker.sessionId !== sessionId || entries.length < tracker.index) {
		tracker.sessionId = sessionId;
		tracker.index = 0;
		tracker.scan = createScan(sessionId);
	}
	for (const entry of entries.slice(tracker.index)) feedEntry(tracker.scan, entry, 0);
	tracker.index = entries.length;
	return tracker.scan;
}

function percentOf(tokens: number | null, contextWindow: number | undefined): number | null {
	return tokens !== null && contextWindow ? (tokens / contextWindow) * 100 : null;
}

async function readIfPresent(scan: Scan, file: string): Promise<void> {
	try {
		await readNew(scan, file);
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code !== "ENOENT") scan.partial = true;
	}
}

function scanOf(scans: Map<string, Scan>, { sessionId, since }: Child, file: string): Scan {
	const scan = scans.get(file) ?? createScan(sessionId, since);
	scans.set(file, scan);
	return scan;
}

function finishedNode({ sessionId, label, definition, usage }: Child): Node {
	return { sessionId, label, definition, state: "finished", tokens: usage?.tokens ?? null, contextWindow: usage?.contextWindow, percent: usage?.percent ?? null };
}

export async function sampleChildren(root: Scan, scans: Map<string, Scan>, options: SampleOptions = {}): Promise<Sample> {
	const nodes: Node[] = [];
	for (const child of listChildren(root)) {
		for (const file of child.earlierPaths ?? []) await readIfPresent(scanOf(scans, child, file), file);
		const childScan = scanOf(scans, child, child.sessionPath);
		if (!(child.done && childScan.final)) await readIfPresent(childScan, child.sessionPath);
		childScan.final = child.done;
		if (child.done) {
			nodes.push(finishedNode(child));
			continue;
		}
		const tokens = scanTokens(childScan);
		const contextWindow = childScan.provider && childScan.modelId ? options.windowOf?.(childScan.provider, childScan.modelId) : undefined;
		nodes.push({ sessionId: child.sessionId, label: child.label, definition: child.definition, state: "live", tokens, contextWindow, percent: percentOf(tokens, contextWindow) });
	}
	const touched = [root, ...scans.values()];
	const tree = touched.reduce<UsageTotals>(
		(sum, scan) => ({ tokens: sum.tokens + scan.usage.tokens, cost: sum.cost + scan.usage.cost }),
		{ tokens: 0, cost: 0 },
	);
	return { nodes, partial: touched.some((scan) => scan.partial), session: scanUsage(root), tree };
}

const coldSessions = new Map<string, { mtimeMs: number; found: string[] }>();

/** A run's session files, oldest first: its seed, then a cold worker's sessions, listed again only when its session directory changed. Once its files are gone, its retained accounting sessions `<name>-<id>.jsonl` and `<name>-<id>-<id8>.jsonl`. */
function forkSessionFiles({ files = "", model, name, id }: Run): string[] {
	const retained = path.join(getAgentDir(), "sessions", "pi-context");
	const kept = fs.existsSync(files) || !fs.existsSync(retained) ? [] : fs.readdirSync(retained).filter((file) => file.startsWith(`${name}-${id}`) && /^(-[0-9a-f]{8})?\.jsonl$/.test(file.slice(`${name}-${id}`.length)));
	if (kept.length) return kept.map((file) => path.join(retained, file));
	const mtimeMs = model ? fs.statSync(path.join(files, "session"), { throwIfNoEntry: false })?.mtimeMs : undefined;
	if (mtimeMs !== undefined && coldSessions.get(files)?.mtimeMs !== mtimeMs) coldSessions.set(files, { mtimeMs, found: coldSessionFilesOf(files) });
	return [path.join(files, "seed.jsonl"), ...((mtimeMs !== undefined && coldSessions.get(files)?.found) || [])];
}

/** A team's members: from its run dir, else from the runs its retained sessions saved once the run dir is swept. */
const membersOfTeam = (team: Run, sampled: Set<string>): Run[] =>
	fs.existsSync(team.files ?? "") ? membersOf(team.files ?? "") : [...savedRuns(forkSessionFiles(team).flatMap((file) => cachedRunEntries(file, sampled)), RUN_TYPE, new RunSaves(), (run) => run.owner === team.id).values()];

/** Records each fork run and team member that is not queued as a child of the root, a finished one with its last sampled context. A member of a team that is no longer live counts as finished, and an ended team's members are read only on the first sample that finds it ended. A run already tracked as finished keeps its session paths until a resume moves its start time, so the sample does not list its files again. Session files this sample did not ask for are dropped from the run record cache. */
export function addForkChildren(root: Scan, scans: Map<string, Scan>, runs: Run[]): void {
	const sampled = new Set<string>();
	const members = runs.flatMap((run) => (run.role === "team" && run.files && !root.children.get(run.id)?.done ? membersOfTeam(run, sampled).map((member) => (isLive(run) ? member : { ...member, state: "done" as const })) : []));
	pruneRunEntries(sampled);
	for (const run of [...runs, ...members].filter((candidate) => !candidate.queued)) {
		const done = !isLive(run);
		const tracked = root.children.get(run.id);
		const [sessionPath, ...earlierPaths] = tracked && ((tracked.done && done && tracked.startedAt === run.startedAt) || !fs.existsSync(run.files ?? "")) ? [tracked.sessionPath, ...(tracked.earlierPaths ?? [])] : forkSessionFiles(run).reverse();
		const scan = scans.get(sessionPath);
		root.children.set(run.id, {
			sessionId: run.id,
			sessionPath,
			earlierPaths,
			label: run.name,
			definition: run.role,
			done,
			usage: done ? { tokens: scan ? scanTokens(scan) : null, contextWindow: 0, percent: null } : undefined,
			since: run.firstStartedAt ?? run.startedAt,
			startedAt: run.startedAt,
		});
	}
}

type LeadUsage = Pick<ContextUsage, "tokens" | "contextWindow" | "percent"> | undefined;

function formatUsage(tokens: number | null, contextWindow: number | undefined, percent: number | null): string {
	if (tokens === null) return "unknown";
	if (!contextWindow || percent === null) return formatTokens(tokens);
	return `${formatTokens(tokens)} / ${formatTokens(contextWindow)} (${Math.round(percent)}%)`;
}

function liveTotal(lead: LeadUsage, sample: Sample): { tokens: number; sessions: number; unknown: boolean } {
	const values = [lead?.tokens ?? null, ...sample.nodes.filter((node) => node.state === "live").map((node) => node.tokens)];
	return { tokens: values.reduce<number>((sum, tokens) => sum + (tokens ?? 0), 0), sessions: values.length, unknown: values.includes(null) };
}

export function formatContext(sample: Sample): string {
	return `\u03a3${formatTokens(sample.tree.tokens)} ${sample.partial ? "partial" : ""}`.trimEnd();
}

export function formatCost(sample: Sample): string {
	return `${formatDollars(sample.session.cost)}/${formatDollars(sample.tree.cost)}`;
}

type EventSource = Pick<ExtensionAPI, "events">;
type StatusUi = Pick<ExtensionContext["ui"], "setStatus">;

function variableActive({ events }: EventSource, key: string): boolean {
	const probe = { supported: false, active: false, key };
	events.emit(CAPABILITY_EVENT, probe);
	return probe.active;
}

export function publishFooter(pi: EventSource, ui: StatusUi, sample: Sample): void {
	const cost = formatCost(sample);
	if (variableActive(pi, CONTEXT_VARIABLE) && variableActive(pi, COST_VARIABLE)) {
		const context = formatContext(sample);
		pi.events.emit(VARIABLE_EVENT, { key: CONTEXT_VARIABLE, text: context });
		pi.events.emit(VARIABLE_EVENT, { key: COST_VARIABLE, text: cost });
		ui.setStatus(STATUS_KEY, undefined);
	} else {
		ui.setStatus(STATUS_KEY, `${formatContext(sample)} ${cost}`);
	}
}

export function clearFooter(pi: EventSource, ui: StatusUi): void {
	for (const key of [CONTEXT_VARIABLE, COST_VARIABLE]) pi.events.emit(VARIABLE_EVENT, { key, text: undefined });
	ui.setStatus(STATUS_KEY, undefined);
}

function nodeLine(node: Node, indent: string): string {
	return `${indent}${node.label} (${node.definition})  ${formatUsage(node.tokens, node.contextWindow, node.percent)}`;
}

export function formatReport(lead: LeadUsage, sample: Sample): string {
	const { tokens, sessions, unknown } = liveTotal(lead, sample);
	const ended = sample.nodes.filter((node) => node.state !== "live");
	return [
		`Live context: ${formatTokens(tokens)}${unknown ? "+" : ""} across ${sessions} sessions${sample.partial ? " (partial)" : ""}`,
		"Running",
		`  lead  ${lead ? formatUsage(lead.tokens, lead.contextWindow, lead.percent) : "unknown"}`,
		...sample.nodes.filter((node) => node.state === "live").map((node) => nodeLine(node, "  ")),
		...(ended.length ? ["Finished (last known)", ...ended.map((node) => nodeLine(node, "  "))] : []),
		`Tree cumulative: ${formatTokens(sample.tree.tokens)} tokens, ${formatDollars(sample.tree.cost)}`,
	].join("\n");
}

/** Parses a file's text, or returns the fallback when the file cannot be read or parsed. */
function readParsed<T>(file: string, parse: (text: string) => T, fallback: T): T {
	try {
		return parse(fs.readFileSync(file, "utf8"));
	} catch {
		return fallback;
	}
}

const readJson = (file: string): Record<string, unknown> => readParsed(file, JSON.parse, {});

export function readConfig(file: string): { footer: boolean; intervalSeconds: number } {
	const config = readJson(file);
	const interval = typeof config.intervalSeconds === "number" ? config.intervalSeconds : DEFAULT_INTERVAL_SECONDS;
	return { footer: config.footer === true, intervalSeconds: Math.max(MIN_INTERVAL_SECONDS, interval) };
}

export function writeFooterSetting(file: string, footer: boolean): void {
	fs.writeFileSync(file, `${JSON.stringify({ ...readJson(file), footer }, null, 2)}\n`);
}

export default function (pi: ExtensionAPI, { now = Date.now }: { now?: () => number } = {}) {
	const configPath = path.join(getAgentDir(), CONFIG_FILE);
	const tracker = createLeadTracker();
	// Kept on globalThis, so a reload of the same session reuses the fork file scans instead of reading every file again.
	const shared = ((globalThis as Record<symbol, unknown>)[SCANS] ??= { session: undefined, scans: new Map<string, Scan>() }) as { session?: string; scans: Map<string, Scan> };
	const scans = shared.scans;
	const [rates, contextRates]: { at: number; tokens: number }[][] = [[], []];
	let [footerOn, sampling, queue]: [boolean, boolean, Promise<unknown>] = [false, false, Promise.resolve()];
	let timer: ReturnType<typeof setInterval> | undefined;

	function sample(ctx: ExtensionContext): Promise<{ lead: LeadUsage; sampled: Sample }> {
		const run = queue.then(async () => {
			const root = syncLead(tracker, ctx.sessionManager.getSessionId(), entriesOf(ctx.sessionManager) as readonly Entry[]);
			addForkChildren(root, scans, forkRegistry()?.withArchived() ?? []);
			const windowOf = (provider: string, modelId: string) => ctx.modelRegistry.find(provider, modelId)?.contextWindow;
			return { lead: ctx.getContextUsage(), sampled: { ...(await sampleChildren(root, scans, { windowOf })), cache: cacheRates(entriesOf(ctx.sessionManager) as readonly Entry[]) } };
		});
		queue = run.catch(() => undefined);
		return run;
	}

	function stopSampler(): void {
		clearInterval(timer);
		timer = undefined;
	}
	function startSampler(ctx: ExtensionContext): void {
		stopSampler();
		const tick = async (): Promise<void> => {
			if (sampling) return;
			sampling = true;
			try {
				const { lead, sampled } = await sample(ctx);
				const at = now();
				const sigmaPerMin = trackRate(rates, at, sampled.tree.tokens);
				const contextTokens = lead?.tokens ?? 0;
				pi.events.emit(PACE_EVENT, { at, sigmaPerMin, contextTokens, contextPerMin: trackGrowth(contextRates, at, contextTokens), contextWindow: lead?.contextWindow ?? 0 } satisfies PaceSample);
				if (footerOn) publishFooter(pi, ctx.ui, sampled);
			} catch {
				stopSampler();
			} finally {
				sampling = false;
			}
		};
		timer = setInterval(detach(tick), readConfig(configPath).intervalSeconds * MS_PER_SECOND).unref();
		detach(tick)();
	}

	async function setFooter(ctx: ExtensionCommandContext, value: string): Promise<void> {
		if (value !== "on" && value !== "off") {
			ctx.ui.notify("Usage: /context-total [footer on|off]", "warning");
			return;
		}
		writeFooterSetting(configPath, value === "on");
		footerOn = value === "on";
		if (footerOn) startSampler(ctx);
		else clearFooter(pi, ctx.ui);
		ctx.ui.notify(`context-total footer ${value}`, "info");
	}

	pi.on("session_start", (_event, ctx) => {
		if (ctx.mode !== "tui") return;
		const id = ctx.sessionManager.getSessionId();
		if (id !== shared.session) scans.clear();
		shared.session = id;
		rates.length = contextRates.length = 0;
		footerOn = readConfig(configPath).footer;
		startSampler(ctx);
	});
	pi.on("session_shutdown", (_event, ctx) => {
		if (ctx.mode !== "tui") return;
		stopSampler();
		clearFooter(pi, ctx.ui);
	});
	pi.registerCommand("context-total", {
		description: "Live context total of this session and its running agents. `footer on|off` toggles the status line.",
		handler: async (args, ctx) => {
			if (ctx.mode !== "tui") return;
			const [word, value = ""] = args.trim().split(/\s+/);
			if (word === "footer") return setFooter(ctx, value);
			if (word) {
				ctx.ui.notify("Usage: /context-total [footer on|off]", "warning");
				return;
			}
			const { lead, sampled } = await sample(ctx);
			ctx.ui.notify(formatReport(lead, sampled), "info");
		},
	});
}
