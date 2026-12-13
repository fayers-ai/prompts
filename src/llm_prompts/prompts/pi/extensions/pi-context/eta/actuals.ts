// Appends one row per finished fork to the task ETA actuals file and rebuilds the table with `llm-prompts eta build`, which also sends the row's `task_finished` telemetry event, and backfills rows from the accounting sessions: `node eta/actuals.ts --backfill [--agent-dir <path>]` prints the rows added.
// Env: XDG_STATE_HOME (holds `llm-prompts/eta/actuals.jsonl`, default `~/.local/state`), PI_CODING_AGENT_SESSION_DIR (the accounting sessions the backfill reads)
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { Run } from "../registry.ts";
import type { Usage } from "../runner.ts";
import { sessionsRoot } from "../usage-sessions.ts";

/** One finished task. `type` and `typeSource` are the estimate key's type and where it came from, null for a backfilled row. `estimate` is the estimate shown at start, null until there is a table. */
export type Actual = {
	ts: number;
	run: string;
	key: { type: string; typeSource: "work" | "branch" | "role" | null; role: string; agent: string | null; model: string | null };
	outcome: string | null;
	turns: number;
	tokens: Usage;
	wallMs: number;
	estimate: number | null;
};

/** `llm-prompts/eta/actuals.jsonl` in `$XDG_STATE_HOME`, else `~/.local/state`. */
export const actualsFile = (): string => path.join(process.env.XDG_STATE_HOME || path.join(os.homedir(), ".local", "state"), "llm-prompts", "eta", "actuals.jsonl");

const append = (rows: Actual[]) => {
	const file = actualsFile();
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.appendFileSync(file, rows.map((row) => `${JSON.stringify(row)}\n`).join(""));
};

const noUsage = (): Usage => ({ input: 0, output: 0, cacheRead: 0, cacheWrite: 0 });

/** The fork mode of a run as the delegate was started: `from` joined a finished fork's session, a model means cold, else warm. */
const forkModeOf = (run: Run): string => (run.from ? "from" : run.model ? "cold" : "warm");

/** The `llm-prompts eta build` arguments that also send the `task_finished` event of a row. */
export const finishedArgs = (row: Actual, run: Run): string[] => ["--finished", JSON.stringify(row), "--fork-mode", forkModeOf(run)];

/** Rebuilds `eta/table.json` in the background. A failure leaves the old table. */
const rebuildTable = (args: string[]) => spawn("llm-prompts", ["eta", "build", ...args], { detached: true, stdio: "ignore" }).on("error", () => undefined).unref();

/** Appends the row of an ended run and rebuilds the table. Failing to write loses the row only. */
export function recordActual(run: Run, usage: Usage = noUsage()): void {
	try {
		const ts = run.endedAt ?? Date.now();
		const row: Actual = { ts, run: run.id, key: run.eta?.key ?? { type: run.agent ?? run.role, typeSource: "role", role: run.role, agent: run.agent ?? null, model: run.model ?? null }, outcome: run.outcome ?? run.state, turns: run.turnsUsed ?? 0, tokens: usage, wallMs: ts - (run.firstStartedAt ?? run.startedAt), estimate: run.eta?.minutes ?? null };
		append([row]);
		rebuildTable(finishedArgs(row, run));
	} catch { /* the ETA data is optional */ }
}

type Line = { type: string; id: string; timestamp?: string; piContextForkInfo?: { role?: string; model?: string }; message?: { role?: string; usage?: Partial<Usage> } };

const backfillRow = (lines: Line[], known: Set<string>): Actual | undefined => {
	const [header] = lines;
	const info = header?.piContextForkInfo;
	if (header?.type !== "session" || !info?.role || known.has(header.id)) return undefined;
	const tokens = noUsage();
	let turns = 0;
	for (const { message } of lines) {
		if (message?.role !== "assistant") continue;
		turns++;
		for (const key of Object.keys(tokens) as (keyof Usage)[]) tokens[key] += Number(message.usage?.[key]) || 0;
	}
	const end = Date.parse(lines[lines.length - 1].timestamp ?? "");
	return { ts: end, run: header.id, key: { type: "unknown", typeSource: null, role: info.role, agent: null, model: info.model ?? null }, outcome: null, turns, tokens, wallMs: end - Date.parse(header.timestamp ?? ""), estimate: null };
};

/** Adds a row, with type `unknown`, for each accounting session whose id has no row yet. Returns how many it added. */
export async function backfillActuals(agentDir = getAgentDir()): Promise<number> {
	const file = actualsFile();
	const known = new Set((fs.existsSync(file) ? fs.readFileSync(file, "utf8").trim().split("\n").filter(Boolean) : []).map((line) => (JSON.parse(line) as Actual).run));
	const dir = sessionsRoot(agentDir);
	const names = fs.existsSync(dir) ? fs.readdirSync(dir).filter((entry) => entry.endsWith(".jsonl")) : [];
	const rows = names.flatMap((name) => backfillRow(fs.readFileSync(path.join(dir, name), "utf8").trim().split("\n").map((line) => JSON.parse(line) as Line), known) ?? []);
	if (rows.length) append(rows);
	return rows.length;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const args = process.argv.slice(2);
	if (args[0] !== "--backfill" || (args.length !== 1 && (args.length !== 3 || args[1] !== "--agent-dir"))) throw new Error("Usage: node actuals.ts --backfill [--agent-dir <path>]");
	console.log(await backfillActuals(args[2] && path.resolve(args[2])));
}
