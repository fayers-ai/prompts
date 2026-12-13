// Reads the task ETA table that `llm-prompts eta build` writes next to the actuals file, and looks up the remaining work for a run.
// Env: XDG_STATE_HOME (holds `llm-prompts/eta/table.json`, default `~/.local/state`)
import fs from "node:fs";
import path from "node:path";
import { actualsFile } from "./actuals.ts";

type Spread = { p50: number; p80: number };
/** What is left at a checkpoint: minutes, turns and tokens, as the median and the 80th percentile. */
export type Remaining = { minutes: Spread; turns: Spread; tokens: Spread };
export type EtaTable = { version: 1; checkpoints: number[]; rows: Record<string, { runs: number; at: Record<string, Remaining> }>; calls?: Record<string, { runs: number } & Spread> };
export type EtaKey = { type: string; role: string; agent: string | null; model: string | null };
export type EtaLookup = Remaining & { level: "key" | "model" | "type" | "role"; checkpoint: number; runs: number };

/** `table.json` next to the actuals file. */
export const tableFile = (): string => path.join(path.dirname(actualsFile()), "table.json");

/** The table, or undefined when it is missing or unreadable. */
export function readTable(): EtaTable | undefined {
	try {
		return JSON.parse(fs.readFileSync(tableFile(), "utf8")) as EtaTable;
	} catch {
		return undefined;
	}
}

/** The row for the key, else for type+role+model, type+role, then role, at the nearest checkpoint at or below `turns`. */
export function lookupEta(table: EtaTable, key: EtaKey, turns: number): EtaLookup | undefined {
	const ids: [EtaLookup["level"], unknown[]][] = [
		["key", [key.type, key.role, key.agent, key.model]],
		["model", [key.type, key.role, key.model]],
		["type", [key.type, key.role]],
		["role", [key.role]],
	];
	for (const [level, parts] of ids) {
		const row = table.rows[JSON.stringify([level, ...parts])];
		const checkpoint = row && Object.keys(row.at).map(Number).filter((c) => c <= turns).sort((a, b) => b - a)[0];
		if (row && checkpoint !== undefined) return { ...row.at[String(checkpoint)], level, checkpoint, runs: row.runs };
	}
	return undefined;
}

/** The typical calls of runs of `role` on `model`, else undefined. */
export const typicalCalls = (table: EtaTable | undefined, role: string, model: string): number | undefined => table?.calls?.[JSON.stringify([role, model])]?.p50;
