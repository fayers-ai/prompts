// Reads the task ETA table that `fai-prompts eta build` writes next to the actuals file, and looks up the remaining work for a run.
// Env: XDG_STATE_HOME (holds `llm-prompts/eta/table.json`, default `~/.local/state`)
import fs from "node:fs";
import path from "node:path";
import { actualsFile } from "./actuals.ts";

type Spread = { p50: number; p80: number };
/** What is left at a checkpoint: minutes, turns and tokens, as the median and the 80th percentile. */
export type Remaining = { minutes: Spread; turns: Spread; tokens: Spread };
type EtaRow = { runs: number; chars?: number; at: Record<string, Remaining>; after?: Record<string, Remaining> };
export type EtaTable = { version: 1; checkpoints: number[]; minuteCheckpoints?: number[]; rows: Record<string, EtaRow>; calls?: Record<string, { runs: number } & Spread>; sizeSlope?: Record<string, number> };
export type EtaKey = { type: string; role: string; agent: string | null; model: string | null };
export type EtaLookup = Remaining & { level: "key" | "model" | "type" | "role"; checkpoint: number; runs: number; timed?: true };

/** `table.json` next to the actuals file. */
export const tableFile = (): string => path.join(path.dirname(actualsFile()), "table.json");

let cached: { file: string; mtimeMs: number; size: number; table: EtaTable } | undefined;

/** The table, or undefined when it is missing or unreadable. The panel asks on every render, so an unchanged file is parsed once. */
export function readTable(): EtaTable | undefined {
	try {
		const file = tableFile();
		const { mtimeMs, size } = fs.statSync(file);
		if (cached?.file === file && cached.mtimeMs === mtimeMs && cached.size === size) return cached.table;
		const table = JSON.parse(fs.readFileSync(file, "utf8")) as EtaTable;
		cached = { file, mtimeMs, size, table };
		return table;
	} catch {
		return undefined;
	}
}

const spread = (a: Spread, b: Spread, f: number): Spread => ({ p50: a.p50 + (b.p50 - a.p50) * f, p80: a.p80 + (b.p80 - a.p80) * f });

/** The remaining work `f` of the way from checkpoint `a` to the next checkpoint `b`. */
const between = (a: Remaining, b: Remaining, f: number): Remaining => ({ minutes: spread(a.minutes, b.minutes, f), turns: spread(a.turns, b.turns, f), tokens: spread(a.tokens, b.tokens, f) });

/** The remaining work at `x` among `points`: interpolated between the point at or below and the next one, the first point below them all, the last point past them all. */
const interpolate = (points: Record<string, Remaining>, x: number): Remaining => {
	const grid = Object.keys(points).map(Number).sort((p, q) => p - q);
	const below = grid.filter((c) => c <= x).pop();
	const next = grid.find((c) => c > x);
	if (below === undefined || next === undefined) return points[String(below ?? grid[0])];
	return between(points[String(below)], points[String(next)], (x - below) / (next - below));
};

const scale = (left: Remaining, f: number): Remaining => {
	const by = (s: Spread): Spread => ({ p50: s.p50 * f, p80: s.p80 * f });
	return { minutes: by(left.minutes), turns: by(left.turns), tokens: by(left.tokens) };
};

const atLeast = (a: Spread, b: Spread): Spread => ({ p50: Math.max(a.p50, b.p50), p80: Math.max(a.p80, b.p80) });
/** The `after` list and elapsed minutes when both exist, and whether the elapsed time is within the list. */
const elapsedBound = (after: EtaRow["after"], elapsed: number | undefined) =>
	after && elapsed !== undefined && Object.keys(after).length > 0 ? { after, elapsed, within: elapsed <= Math.max(...Object.keys(after).map(Number)) } : undefined;

/** The row for the key, else for type+role+model, type+role, then role, at `turns`: interpolated between the checkpoint at or below and the next one, else that checkpoint. With `elapsedMinutes` and an `after` list, the minutes are at least those the elapsed time gives. With `chars` and a size slope, every value scales by the task size against the row's own. */
export function lookupEta(table: EtaTable, key: EtaKey, turns: number, opts: { chars?: number; elapsedMinutes?: number } = {}): EtaLookup | undefined {
	const ids: [EtaLookup["level"], unknown[]][] = [
		["key", [key.type, key.role, key.agent, key.model]],
		["model", [key.type, key.role, key.model]],
		["type", [key.type, key.role]],
		["role", [key.role]],
	];
	const rows = ids.map(([level, parts]) => table.rows[JSON.stringify([level, ...parts])]);
	for (const [i, row] of rows.entries()) {
		const checkpoint = row && Object.keys(row.at).map(Number).filter((c) => c <= turns).sort((a, b) => b - a)[0];
		if (!row || checkpoint === undefined) continue;
		let left = interpolate(row.at, turns);
		const timed = elapsedBound(row.after, opts.elapsedMinutes);
		if (timed) left = { ...left, minutes: atLeast(left.minutes, interpolate(timed.after, timed.elapsed).minutes) };
		const base = rows.slice(i).find((r) => r?.chars)?.chars;
		const slope = table.sizeSlope?.[key.role];
		if (opts.chars && base && slope !== undefined) left = scale(left, (opts.chars / base) ** slope);
		return { ...left, level: ids[i][0], checkpoint, runs: row.runs, ...(timed?.within && { timed: true as const }) };
	}
	return undefined;
}

/** The typical calls of runs of `role` on `model`, else undefined. */
export const typicalCalls = (table: EtaTable | undefined, role: string, model: string): number | undefined => table?.calls?.[JSON.stringify([role, model])]?.p50;
