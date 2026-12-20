// Appends one row per finished fork to the task ETA actuals file and rebuilds the table with `fai-prompts eta build` and backfills rows from the accounting sessions: `node eta/actuals.ts --backfill [--agent-dir <path>]` prints the rows added, and `--task-chars [--agent-dir <path>]` writes the task text length of each row without one to `task-chars.jsonl` and prints the lines added.
// Config: `eta.record_task_text` in config.toml (installed as `etaRecordTaskText`) keeps the task text in each row. Env: XDG_STATE_HOME (holds `llm-prompts/eta/actuals.jsonl`, default `~/.local/state`), PI_CODING_AGENT_SESSION_DIR (the accounting sessions the backfill reads)
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { StringDecoder } from "node:string_decoder";
import { fileURLToPath } from "node:url";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { Run } from "../registry.ts";
import type { Usage } from "../runner.ts";
import { taskOfMessage } from "../forks/seed.ts";
import { installedValue } from "../installed.ts";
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
	taskChars?: number;
	task?: string;
	turnLimit?: number;
	owner?: string;
};

/** `llm-prompts/eta/actuals.jsonl` in `$XDG_STATE_HOME`, else `~/.local/state`. */
export const actualsFile = (): string => path.join(process.env.XDG_STATE_HOME || path.join(os.homedir(), ".local", "state"), "llm-prompts", "eta", "actuals.jsonl");

const append = (rows: Actual[]) => {
	const file = actualsFile();
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.appendFileSync(file, rows.map((row) => `${JSON.stringify(row)}\n`).join(""));
};

const noUsage = (): Usage => ({ input: 0, output: 0, cacheRead: 0, cacheWrite: 0 });

/** Rebuilds `eta/table.json` in the background. A failure leaves the old table. */
const rebuildTable = () => spawn("fai-prompts", ["eta", "build"], { detached: true, stdio: "ignore" }).on("error", () => undefined).unref();

/** Appends the row of an ended run and rebuilds the table. Failing to write loses the row only. */
export function recordActual(run: Run, usage: Usage = noUsage()): void {
	try {
		const ts = run.endedAt ?? Date.now();
		const row: Actual = { ts, run: run.id, key: run.eta?.key ?? { type: run.agent ?? run.role, typeSource: "role", role: run.role, agent: run.agent ?? null, model: run.model ?? null }, outcome: run.outcome ?? run.state, turns: run.turnsUsed ?? 0, tokens: usage, wallMs: ts - run.startedAt, estimate: run.eta?.minutes ?? null, ...(run.task !== undefined && { taskChars: run.task.length, ...(installedValue("etaRecordTaskText") === true && { task: run.task.slice(0, 2000) /* same cap as the Claude Code mod eta.js */ }) }), ...(run.turnLimit !== undefined && { turnLimit: run.turnLimit }), ...(run.owner !== undefined && { owner: run.owner }) };
		append([row]);
		rebuildTable();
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

type TaskLine = Line & { piContextForkInfo?: { mode?: string }; message?: { role?: string; content?: string | { type?: string; text?: string }[] } };

const taskCharsOf = (lines: TaskLine[]): number | undefined => {
	if (["warm", "from"].includes(lines[0]?.piContextForkInfo?.mode ?? "")) return undefined;
	const content = lines.find(({ message }) => message?.role === "user")?.message?.content;
	const text = typeof content === "string" ? content : (content ?? []).map((part) => part.text ?? "").join("");
	return taskOfMessage(text)?.length;
};

/** The lines of a session file up to and including its first user message, read in chunks so the rest is never loaded. */
const headLines = (file: string): TaskLine[] => {
	const fd = fs.openSync(file, "r");
	const buf = Buffer.alloc(65536);
	const lines: TaskLine[] = [];
	const decoder = new StringDecoder("utf8");
	let rest = "";
	try {
		for (let n = fs.readSync(fd, buf, 0, buf.length, null); n > 0; n = fs.readSync(fd, buf, 0, buf.length, null)) {
			const parts = (rest + decoder.write(buf.subarray(0, n))).split("\n");
			rest = parts.pop() ?? "";
			for (const part of parts.filter(Boolean)) {
				lines.push(JSON.parse(part) as TaskLine);
				if (lines.at(-1)?.message?.role === "user") return lines;
			}
		}
		rest += decoder.end();
		if (rest.trim()) lines.push(JSON.parse(rest) as TaskLine);
	} finally {
		fs.closeSync(fd);
	}
	return lines;
};

/** Appends `{run, taskChars}` to `task-chars.jsonl` for each actuals row with no `taskChars` and no line there yet, from its accounting session, matched by the `-<run>.jsonl` file-name suffix. Returns how many it added. */
export async function fillTaskChars(agentDir = getAgentDir()): Promise<number> {
	const file = actualsFile();
	const sizes = path.join(path.dirname(file), "task-chars.jsonl");
	const read = (name: string) => (fs.existsSync(name) ? fs.readFileSync(name, "utf8").trim().split("\n").filter(Boolean).map((line) => JSON.parse(line) as { run: string; taskChars?: number }) : []);
	const known = new Set(read(sizes).map(({ run }) => run));
	const wanted = new Set(read(file).filter((row) => row.taskChars === undefined && !known.has(row.run)).map(({ run }) => run));
	const dir = sessionsRoot(agentDir);
	const names = fs.existsSync(dir) ? fs.readdirSync(dir) : [];
	const found = new Map<string, number>();
	for (const name of names) {
		const run = /-([^-]+)\.jsonl$/.exec(name)?.[1];
		let taskChars: number | undefined;
		try {
			taskChars = run && wanted.has(run) ? taskCharsOf(headLines(path.join(dir, name))) : undefined;
		} catch {
			continue;
		}
		if (run && taskChars !== undefined) found.set(run, taskChars);
	}
	const out = [...wanted].flatMap((run) => (found.has(run) ? [`${JSON.stringify({ run, taskChars: found.get(run) })}\n`] : []));
	if (out.length) fs.appendFileSync(sizes, out.join(""));
	return out.length;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const args = process.argv.slice(2);
	const mode = args[0];
	if ((mode !== "--backfill" && mode !== "--task-chars") || (args.length !== 1 && (args.length !== 3 || args[1] !== "--agent-dir"))) throw new Error("Usage: node actuals.ts --backfill|--task-chars [--agent-dir <path>]");
	const dir = args[2] && path.resolve(args[2]);
	console.log(await (mode === "--backfill" ? backfillActuals(dir) : fillTaskChars(dir)));
}
