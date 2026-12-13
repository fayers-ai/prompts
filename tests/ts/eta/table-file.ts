import fs from "node:fs";
import path from "node:path";

export const WRITER_ETA_KEY = { type: "fix", typeSource: "work" as const, role: "writer", agent: null, model: null };

/** Writes a table whose writer role takes 12.4 minutes, 40 turns and 1.2M tokens at turn 0, as `llm-prompts eta build` would, under `stateHome`. */
export function writeTable(stateHome: string): void {
	const file = path.join(stateHome, "llm-prompts", "eta", "table.json");
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, JSON.stringify({ version: 1, checkpoints: [0], rows: { '["role","writer"]': { runs: 9, at: { "0": { minutes: { p50: 12.4, p80: 20 }, turns: { p50: 40, p80: 60 }, tokens: { p50: 1_200_000, p80: 2_000_000 } } } } } }));
}
