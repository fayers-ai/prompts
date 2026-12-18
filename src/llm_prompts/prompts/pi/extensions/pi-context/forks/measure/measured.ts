// Measures from recent fork accounting sessions when a warm fork beats a cold one: the context size cutoff and the typical number of calls, per model and role. The typical calls come from the task ETA table first.
// Config: `measured` in pi-context/forks.json in the pi agent directory (written here, kept by fai-prompts install): { [model]: { [role]: { cutoff, calls } } }
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { detach } from "../../../core/detached.js";
import { readTable, typicalCalls } from "../../eta/table.ts";
import { installedOr } from "../../installed.ts";
import { type ForkInfo, sessionsRoot } from "../../usage-sessions.ts";
import { warmMax } from "../settings.ts";
import { inlineRatio, mainPoints, type Point } from "./inline.ts";

export type Measure = { cutoff: number; calls: number; ratio?: number };
export type Measured = Record<string, Record<string, Measure>>;
type Sample = { start: number; cost: number; calls: number };
type Entry = { type?: string; piContextForkInfo?: ForkInfo; message?: { role?: string; usage?: { input?: number; cacheRead?: number; cacheWrite?: number; cost?: { total?: number } } } };

/** Fewest warm and cold sessions a key needs before its measure replaces the constants. */
export const MIN_SAMPLES = 20;
export const WINDOW_MS = 7 * 24 * 60 * 60_000;
const INTERVAL_MS = 24 * 60 * 60_000;
const MARK = ".measured";
const HEAD_BYTES = 16_384;
/** Fork accounting sessions are small, so a larger file is not read whole. */
export const MAX_BYTES = 16 * 1024 * 1024;

/** Whether the first line of `file` is a header with fork info, read from its first bytes only. */
async function hasForkInfo(file: string): Promise<boolean> {
	const handle = await fs.promises.open(file, "r").catch(() => undefined);
	if (!handle) return false;
	try {
		const buffer = Buffer.alloc(HEAD_BYTES);
		const { bytesRead } = await handle.read(buffer, 0, HEAD_BYTES, 0);
		const head = buffer.toString("utf8", 0, bytesRead);
		return head.slice(0, head.indexOf("\n") === -1 ? undefined : head.indexOf("\n")).includes('"piContextForkInfo"');
	} catch { return false; } finally { await handle.close().catch(() => undefined); }
}

/** One accounting session as a sample, or undefined without the header fields or a priced reply, or for a cold fork without a summary cost (an explicit cold fork, which a warm fork does not replace). `start` is the first reply's prompt size, and a cold fork's cost includes its summary. */
export function sampleOf(text: string): { model: string; role: string; mode: string; sample: Sample } | undefined {
	let entries: Entry[];
	try { entries = text.trimEnd().split("\n").map((line) => JSON.parse(line) as Entry); } catch { return undefined; }
	const { role, mode, model, summary } = entries[0]?.piContextForkInfo ?? {};
	if (!role || !model || (mode !== "warm" && (mode !== "cold" || summary === undefined))) return undefined;
	const usages = entries.flatMap((entry) => (entry.type === "message" && entry.message?.role === "assistant" && entry.message.usage ? [entry.message.usage] : []));
	if (usages.length === 0) return undefined;
	const { input = 0, cacheRead = 0, cacheWrite = 0 } = usages[0];
	return { model: model.replace(/:[^:/]*$/, ""), role, mode, sample: { start: input + cacheRead + cacheWrite, cost: usages.reduce((sum, usage) => sum + (usage.cost?.total ?? 0), mode === "cold" ? (summary ?? 0) : 0), calls: usages.length } };
}

/** Least squares line through (start, cost), or undefined when the starts do not vary. */
export function fit(samples: readonly Sample[]): { a: number; b: number } | undefined {
	const n = samples.length;
	const [mx, my] = [samples.reduce((s, p) => s + p.start, 0) / n, samples.reduce((s, p) => s + p.cost, 0) / n];
	const sxx = samples.reduce((s, p) => s + (p.start - mx) ** 2, 0);
	if (!(sxx > 0)) return undefined;
	const b = samples.reduce((s, p) => s + (p.start - mx) * (p.cost - my), 0) / sxx;
	return { a: my - b * mx, b };
}

const optional = (ratio: number | undefined) => (ratio === undefined ? {} : { ratio });
const median = (values: number[]): number => { const sorted = [...values].sort((x, y) => x - y); return sorted[Math.floor((sorted.length - 1) / 2)]; };

/** The measures of grouped samples: a key needs `MIN_SAMPLES` warm samples of its model and role and as many cold samples of the same model and role. The cutoff is (cold mean - a) / b, kept between 0 and half the model's window (a model without a window gets no upper bound). */
export function measure(samples: readonly { model: string; role: string; mode: string; sample: Sample }[], windowOf: (model: string) => number | undefined, inline: Record<string, Point[]> = {}): Measured {
	const out: Measured = {};
	for (const warm of new Set(samples.filter((s) => s.mode === "warm").map((s) => `${s.model}\0${s.role}`))) {
		const [model, role] = warm.split("\0");
		const warms = samples.filter((s) => s.mode === "warm" && s.model === model && s.role === role).map((s) => s.sample);
		const colds = samples.filter((s) => s.mode === "cold" && s.model === model && s.role === role).map((s) => s.sample);
		const line = warms.length >= MIN_SAMPLES && colds.length >= MIN_SAMPLES ? fit(warms) : undefined;
		if (!line || !(line.b > 0)) continue;
		const cold = colds.reduce((sum, s) => sum + s.cost, 0) / colds.length;
		const cutoff = Math.min(Math.max((cold - line.a) / line.b, 0), (windowOf(model) ?? Infinity) / 2);
		out[model] = { ...out[model], [role]: { cutoff: Math.round(cutoff), calls: median(warms.map((s) => s.calls)), ...optional(inlineRatio(warms, inline[model] ?? [])) } };
	}
	return out;
}

/** Writes `measured` into forks.json through a temp file rename, keeping every other key. */
export function storeMeasured(agentDir: string, measured: Measured): void {
	const file = path.join(agentDir, "pi-context", "forks.json");
	let current: Record<string, unknown> = {};
	try { current = JSON.parse(fs.readFileSync(file, "utf8")) ?? {}; } catch { /* a missing or invalid file starts empty */ }
	fs.mkdirSync(path.dirname(file), { recursive: true });
	const temp = `${file}.${randomUUID()}.tmp`;
	try {
		fs.writeFileSync(temp, `${JSON.stringify({ ...current, measured }, null, 2)}\n`);
		fs.renameSync(temp, file);
	} finally { fs.rmSync(temp, { force: true }); }
}

/** Measures the sessions under `sessions` modified in the last 7 days and stores the result, at most once per 24 hours. Returns whether it ran. */
export async function runMeasure(agentDir: string, sessions: string, windowOf: (model: string) => number | undefined, now = Date.now(), main = path.dirname(sessions)): Promise<boolean> {
	const mark = path.join(agentDir, "pi-context", MARK);
	const last = await fs.promises.stat(mark).catch(() => undefined);
	if (last && now - last.mtimeMs < INTERVAL_MS) return false;
	await fs.promises.mkdir(path.dirname(mark), { recursive: true });
	await fs.promises.writeFile(mark, "");
	const samples = [];
	for (const name of await fs.promises.readdir(sessions).catch(() => [])) {
		const file = path.join(sessions, name);
		const stat = await fs.promises.lstat(file).catch(() => undefined);
		if (!name.endsWith(".jsonl") || !stat?.isFile() || now - stat.mtimeMs > WINDOW_MS) continue;
		// Dropping files over MAX_BYTES is intended: they are too large to measure without freezing the UI.
		if (stat.size > MAX_BYTES || !(await hasForkInfo(file))) continue;
		const sample = sampleOf(await fs.promises.readFile(file, "utf8").catch(() => ""));
		if (sample) samples.push(sample);
	}
	const inline = await mainPoints(main, sessions, now);
	storeMeasured(agentDir, measure(samples, windowOf, inline));
	return true;
}

const measureOf = (model: string | undefined, role: string): Measure | undefined => (model === undefined ? undefined : installedOr<Measured>("measured", {})[model.replace(/:[^:/]*$/, "")]?.[role]);

/** The context size above which a warm fork of `role` on `model` costs more than a cold one: the measured cutoff, else `warmMax()`. */
export const warmCutoff = (model: string | undefined, role: string): number => measureOf(model, role)?.cutoff ?? warmMax();

/** The calls p50 of the ETA table for `model` and `role`, else the warm calls p50 measured for them, else undefined. */
export const measuredCalls = (model: string | undefined, role: string): number | undefined => (model === undefined ? undefined : typicalCalls(readTable(), role, model.replace(/:[^:/]*$/, ""))) ?? measureOf(model, role)?.calls;

/** The key `ctx.model` has in `measured`: its provider and id. */
export const modelKey = (ctx: { model?: { provider: string; id: string } }): string | undefined => (ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : undefined);

/** Starts the measuring in the background for a root session, getting each model's window from its registry. A failure leaves the old `measured` as it was. */
export function measureForks(agentDir: string, ctx: { modelRegistry: { find(provider: string, id: string): { contextWindow?: number } | undefined } }): void {
	const windowOf = (model: string) => ctx.modelRegistry.find(model.slice(0, model.indexOf("/")), model.slice(model.indexOf("/") + 1))?.contextWindow;
	detach(() => runMeasure(agentDir, sessionsRoot(agentDir), windowOf).catch(() => undefined))();
}
