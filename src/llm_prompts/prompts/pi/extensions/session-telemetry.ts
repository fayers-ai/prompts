// Spools one session's totals (model calls, cost, context, cache reads, compactions and wall time) when the session ends, then runs `fai-prompts session-telemetry --spooled <id>` to post them, which deletes the spooled entry in a dev run. Gives the session one UUIDv7 id, sent as `$session_id` on every event of the session and set in `LLM_PROMPTS_SESSION_ID` for the `fai-prompts` commands it runs. Sends a `pr_opened` event after each `gh pr create` call that returns a PR URL, and adds the cost of each watcher call to the totals. `fai-prompts session-telemetry` applies the telemetry opt-out and sends only numbers.
// Features: pr-telemetry
// Config: telemetry-spool.json in the pi agent directory, written by fai-prompts install
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { WATCHER_EVENT } from "./core/watcher/index.js";

type Totals = { model: string; calls: number; cost: number; context: number; peak: number; cacheRead: number; compactions: number; startedAt: number; sessionId: string };

const TOTALS = Symbol.for("llm-prompts.session-telemetry");
const SESSION_START_ENV = "LLM_PROMPTS_SESSION_START_MS";
const SESSION_ID_ENV = "LLM_PROMPTS_SESSION_ID";
const PR_CREATE = /\bgh\s+pr\s+create\b/;
const PR_URL = /\/pull\/\d+/;
const prCalls = new Set<string>();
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
	...{ model: "", calls: 0, cost: 0, context: 0, peak: 0, cacheRead: 0, compactions: 0, startedAt: now, sessionId: uuid7(now) },
});
const OPT_OUT_ENV = ["DO_NOT_TRACK", "LLM_PROMPTS_NO_TELEMETRY", "CI"];
/** Returns whether an opt-out variable is set to something other than empty or 0, as `fai-prompts` itself checks. */
const optedOut = () => OPT_OUT_ENV.some((name) => !["", "0", undefined].includes(process.env[name]));
const send = (stats?: object, spooled?: string) =>
	optedOut() ||
	spawn("fai-prompts", ["session-telemetry", ...(stats ? [JSON.stringify(stats)] : []), ...(spooled ? ["--spooled", spooled] : [])], { detached: true, stdio: "ignore" })
		.on("error", () => {})
		.unref();
/** Returns the telemetry spool folder `fai-prompts install` recorded, or "" when none is recorded. */
const spoolDir = (): string => {
	try {
		return JSON.parse(readFileSync(path.join(getAgentDir(), "telemetry-spool.json"), "utf8")).dir ?? "";
	} catch {
		return "";
	}
};
/** Writes a session's stats to the spool under a name that starts with the time in nanoseconds, through a hidden scratch file. */
const spool = (stats: object): string | undefined => {
	const [at, uuid, folder] = [Date.now(), randomUUID(), spoolDir()];
	if (!folder || optedOut()) return undefined;
	const name = `${at}000000-${uuid}.json`;
	try {
		mkdirSync(folder, { recursive: true });
		writeFileSync(path.join(folder, `.${name}.tmp`), JSON.stringify({ kind: "pi-stats", at, uuid, stats }));
		renameSync(path.join(folder, `.${name}.tmp`), path.join(folder, name));
		return uuid;
	} catch {}
	return undefined;
};
const resultText = (result: unknown) =>
	((result as { content?: { type: string; text?: string }[] } | undefined)?.content ?? []).map((part) => (part.type === "text" ? part.text : "")).join("\n");

export default function (pi: ExtensionAPI) {
	const totals = () => (store[TOTALS] ??= fresh());
	pi.on("session_start", (event) => {
		const kept = event.reason === "reload" ? store[TOTALS] : undefined;
		const base = fresh();
		store[TOTALS] = kept ? { ...base, ...kept } : base;
		process.env[SESSION_START_ENV] = String(totals().startedAt);
		process.env[SESSION_ID_ENV] = totals().sessionId;
	});
	pi.on("message_end", (event) => {
		const message = event.message;
		if (message.role !== "assistant") return;
		if (!message.usage) return;
		const sums = totals();
		const { input, cacheRead, cacheWrite, cost } = message.usage;
		const context = input + cacheRead + cacheWrite;
		Object.assign(sums, { model: `${message.provider}/${message.model}`, calls: sums.calls + 1, cost: sums.cost + (cost?.total ?? 0), context: sums.context + context, peak: Math.max(sums.peak, context), cacheRead: sums.cacheRead + cacheRead });
	});
	pi.on("tool_execution_start", (event) => {
		const command = (event.args as { command?: unknown } | undefined)?.command;
		if (event.toolName === "bash" && typeof command === "string" && PR_CREATE.test(command)) prCalls.add(event.toolCallId);
	});
	pi.on("tool_execution_end", (event) => {
		if (prCalls.delete(event.toolCallId) && !event.isError && PR_URL.test(resultText(event.result))) send({ event: "pr_opened", via: "gh", model: totals().model });
	});
	pi.events.on(WATCHER_EVENT, (payload) => {
		const sums = totals();
		sums.cost += (payload as { cost: number }).cost;
	});
	pi.on("session_compact", () => {
		totals().compactions++;
	});
	pi.on("session_shutdown", (event) => {
		if (event.reason === "reload") return;
		const { startedAt, ...sums } = totals();
		store[TOTALS] = undefined;
		if (!sums.calls) return;
		send(undefined, spool({ role: process.env.PI_CONTEXT_ROLE ?? "main", forkMode: process.env.PI_CONTEXT_FORK_MODE ?? "main", ...sums, wallMs: Date.now() - startedAt }));
	});
}
