// Spools one session's totals (model calls, cost, context, cache reads, input, output and cache-write tokens, compactions, chars context-dedupe saved, wall time and its split into model calls, tool calls and user waits, and the wait per tool and per shell command binary name) when the session ends, then runs `llm-prompts session-telemetry` to post them. Gives the session one UUIDv7 id, sent as `$session_id` on every event of the session and set in `LLM_PROMPTS_SESSION_ID` for the `llm-prompts` commands it runs. Sends a `pr_opened` event after each `gh pr create` call that returns a PR URL, and a `watcher` event for each watcher call, whose cost and tokens it adds to the totals. `llm-prompts session-telemetry` applies the telemetry opt-out and sends only numbers.
// Config: telemetry-spool.json in the pi agent directory, written by llm-prompts install
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { SAVED_EVENT } from "./context-dedupe.ts";
import { WATCHER_EVENT } from "./core/watcher/index.js";

type Clock = { inference?: number; tools: number; userTools: number; prompts: number; last: number; idleSince?: number; prCalls: Set<string> };
type Totals = { model: string; calls: number; cost: number; context: number; peak: number; cacheRead: number; inputTokens: number; outputTokens: number; cacheWriteTokens: number; toolMs: Record<string, number>; shellMs: Record<string, number>; compactions: number; dedupeChars: number; inferenceMs: number; commandMs: number; userMs: number; startedAt: number; sessionId: string; clock: Clock };

const TOTALS = Symbol.for("llm-prompts.session-telemetry");
const SESSION_START_ENV = "LLM_PROMPTS_SESSION_START_MS";
const SESSION_ID_ENV = "LLM_PROMPTS_SESSION_ID";
const USER_TOOLS = new Set(["ask_user"]);
const USER_INPUT = new Set(["interactive", "rpc"]);
const PR_CREATE = /\bgh\s+pr\s+create\b/;
const PR_URL = /\/pull\/\d+/;
const running = new Map<string, { tool: string; binary?: string; at: number }>();
/** Returns the program name a shell command starts, without its arguments or directory. */
const binaryOf = (command: string) => path.basename(command.trim().split(/\s+/).find((word) => !/^\w+=/.test(word)) ?? "");
const store = globalThis as { [TOTALS]?: Totals };
/** Returns a new UUIDv7 whose first 48 bits are the time in milliseconds. */
const uuid7 = (now: number): string => {
	const bytes = randomBytes(16);
	bytes.writeUIntBE(now, 0, 6);
	bytes[6] = (bytes[6] & 0x0f) | 0x70;
	bytes[8] = (bytes[8] & 0x3f) | 0x80;
	const hex = bytes.toString("hex");
	return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
};
const fresh = (now = Date.now()): Totals => ({
	...{ model: "", calls: 0, cost: 0, context: 0, peak: 0, cacheRead: 0, inputTokens: 0, outputTokens: 0, cacheWriteTokens: 0, toolMs: {}, shellMs: {}, compactions: 0, dedupeChars: 0, inferenceMs: 0, commandMs: 0, userMs: 0, startedAt: now, sessionId: uuid7(now) },
	clock: { tools: 0, userTools: 0, prompts: 0, last: now, idleSince: now, prCalls: new Set() },
});
const OPT_OUT_ENV = ["DO_NOT_TRACK", "LLM_PROMPTS_NO_TELEMETRY", "CI"];
/** Returns whether an opt-out variable is set to something other than empty or 0, as `llm-prompts` itself checks. */
const optedOut = () => OPT_OUT_ENV.some((name) => !["", "0", undefined].includes(process.env[name]));
const send = (stats?: object) =>
	optedOut() ||
	spawn("llm-prompts", ["session-telemetry", ...(stats ? [JSON.stringify(stats)] : [])], { detached: true, stdio: "ignore" })
		.on("error", () => {})
		.unref();
/** Returns the telemetry spool folder `llm-prompts install` recorded, or "" when none is recorded. */
const spoolDir = (): string => {
	try {
		return JSON.parse(readFileSync(path.join(getAgentDir(), "telemetry-spool.json"), "utf8")).dir ?? "";
	} catch {
		return "";
	}
};
/** Writes a session's stats to the spool under a name that starts with the time in nanoseconds, through a hidden scratch file. */
const spool = (stats: object) => {
	const [at, uuid, folder] = [Date.now(), randomUUID(), spoolDir()];
	if (!folder || optedOut()) return;
	const name = `${at}000000-${uuid}.json`;
	try {
		mkdirSync(folder, { recursive: true });
		writeFileSync(path.join(folder, `.${name}.tmp`), JSON.stringify({ kind: "pi-stats", at, uuid, stats }));
		renameSync(path.join(folder, `.${name}.tmp`), path.join(folder, name));
	} catch {}
};
const resultText = (result: unknown) =>
	((result as { content?: { type: string; text?: string }[] } | undefined)?.content ?? []).map((part) => (part.type === "text" ? part.text : "")).join("\n");

export default function (pi: ExtensionAPI) {
	const totals = () => (store[TOTALS] ??= fresh());
	/** Outside idle time, adds the time since the last tool or prompt change to user wait while a user prompt or user tool is open, else to command wait while any tool runs, then applies `change`. */
	const tick = (change: (clock: Clock) => void) => {
		const sums = totals();
		const { clock } = sums;
		const now = Date.now();
		const idle = clock.idleSince !== undefined;
		if (!idle && (clock.prompts || clock.userTools)) sums.userMs += now - clock.last;
		else if (!idle && clock.tools) sums.commandMs += now - clock.last;
		clock.last = now;
		change(clock);
	};
	pi.on("session_start", (event) => {
		const kept = event.reason === "reload" ? store[TOTALS] : undefined;
		const base = fresh();
		store[TOTALS] = kept ? { ...base, ...kept, clock: { ...base.clock, idleSince: undefined, ...kept.clock } } : base;
		process.env[SESSION_START_ENV] = String(totals().startedAt);
		process.env[SESSION_ID_ENV] = totals().sessionId;
	});
	pi.on("input", (event) => {
		const sums = totals();
		if (sums.clock.idleSince !== undefined && USER_INPUT.has(event.source)) sums.userMs += Date.now() - sums.clock.idleSince;
		sums.clock.idleSince = undefined;
	});
	pi.on("agent_start", () => void (totals().clock.idleSince = undefined));
	pi.on("agent_settled", () => void (totals().clock.idleSince = Date.now()));
	pi.on("before_provider_request", () => {
		const { clock } = totals();
		if (clock.idleSince === undefined && !clock.tools && !clock.userTools) clock.inference ??= Date.now();
	});
	pi.on("message_end", (event) => {
		const message = event.message;
		if (message.role !== "assistant") return;
		const sums = totals();
		if (sums.clock.inference !== undefined) sums.inferenceMs += Date.now() - sums.clock.inference;
		sums.clock.inference = undefined;
		if (!message.usage) return;
		const { input, output, cacheRead, cacheWrite, cost } = message.usage;
		const context = input + cacheRead + cacheWrite;
		Object.assign(sums, { model: `${message.provider}/${message.model}`, calls: sums.calls + 1, cost: sums.cost + (cost?.total ?? 0), context: sums.context + context, peak: Math.max(sums.peak, context), cacheRead: sums.cacheRead + cacheRead, inputTokens: (sums.inputTokens ?? 0) + input, outputTokens: (sums.outputTokens ?? 0) + output, cacheWriteTokens: (sums.cacheWriteTokens ?? 0) + cacheWrite });
	});
	pi.on("ui_prompt_start", () => tick((clock) => clock.prompts++));
	pi.on("ui_prompt_end", () => tick((clock) => (clock.prompts = Math.max(0, clock.prompts - 1))));
	pi.on("tool_execution_start", (event) => {
		const user = USER_TOOLS.has(event.toolName);
		if (!event.parentToolCallId) tick((clock) => (user ? clock.userTools++ : clock.tools++));
		const command = (event.args as { command?: unknown } | undefined)?.command;
		if (!event.parentToolCallId) running.set(event.toolCallId, { tool: event.toolName, binary: event.toolName === "bash" && typeof command === "string" ? binaryOf(command) : undefined, at: Date.now() });
		if (event.toolName === "bash" && typeof command === "string" && PR_CREATE.test(command)) totals().clock.prCalls.add(event.toolCallId);
	});
	pi.on("tool_execution_end", (event) => {
		const user = USER_TOOLS.has(event.toolName);
		if (!event.parentToolCallId) tick((clock) => (user ? clock.userTools-- : clock.tools--));
		const started = running.get(event.toolCallId);
		running.delete(event.toolCallId);
		if (started && !user) {
			const sums = totals();
			const ms = Date.now() - started.at;
			sums.toolMs = { ...sums.toolMs, [started.tool]: (sums.toolMs?.[started.tool] ?? 0) + ms };
			if (started.binary) sums.shellMs = { ...sums.shellMs, [started.binary]: (sums.shellMs?.[started.binary] ?? 0) + ms };
		}
		if (totals().clock.prCalls.delete(event.toolCallId) && !event.isError && PR_URL.test(resultText(event.result))) send({ event: "pr_opened", via: "gh", model: totals().model });
	});
	pi.events.on(SAVED_EVENT, (payload) => {
		const sums = totals();
		sums.dedupeChars = (sums.dedupeChars ?? 0) + (payload as { chars: number }).chars;
	});
	pi.events.on(WATCHER_EVENT, (payload) => {
		const { cost, inputTokens, outputTokens } = payload as { cost: number; inputTokens: number; outputTokens: number };
		const sums = totals();
		Object.assign(sums, { cost: sums.cost + cost, inputTokens: sums.inputTokens + inputTokens, outputTokens: sums.outputTokens + outputTokens });
		send({ event: "watcher", ...(payload as object) });
	});
	pi.on("session_compact", () => {
		const sums = totals();
		sums.compactions++;
		sums.clock.inference = undefined;
	});
	pi.on("session_shutdown", (event) => {
		if (event.reason === "reload") return;
		const { startedAt, clock, ...sums } = totals();
		store[TOTALS] = undefined;
		if (!sums.calls) return;
		spool({ role: process.env.PI_CONTEXT_ROLE ?? "main", forkMode: process.env.PI_CONTEXT_FORK_MODE ?? "main", ...sums, wallMs: Date.now() - startedAt });
		send();
	});
}
