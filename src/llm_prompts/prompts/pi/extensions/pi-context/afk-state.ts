// Records which pi sessions are AFK as files in `pi-context/afk` of the pi agent directory, which scale the fork and review limits by `afkFactor` of `pi-context/forks.json` while a live process has one, and blocks ask_user calls in a session and shows AFK in its footer while it is AFK.
// Commands: /afk [note] (turn AFK on), /back (turn AFK off), ctrl+shift+y (toggle AFK)
import fs from "node:fs";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { branchOf } from "./branch.ts";

const afkDir = (agentDir: string) => path.join(agentDir, "pi-context", "afk");
const HIDDEN_ENTRY = "afk-hidden";
const AFK_BLOCKED = ["ask_user"];
export const AFK_MODE_ENTRY = "afk-mode";
const AFK_SHORTCUT = "ctrl+shift+y";

/** The start time of process `pid` in clock ticks, or undefined where /proc has none. */
const processStart = (pid: number): number | undefined => {
	const tick = Number(fs.readFileSync(`/proc/${pid}/stat`, "utf8").split(")").pop()?.trim().split(/\s+/)[19]);
	return tick > 0 ? tick : undefined;
};

const tryProcessStart = (pid: number) => {
	try {
		return processStart(pid);
	} catch {}
};

/** Whether `file` names a live process. Deletes it when the process is dead or the file is invalid. */
function live(file: string): boolean {
	let ok = false;
	try {
		const [pid, ...start] = fs.readFileSync(file, "utf8").trim().split(/\s+/).map(Number);
		if (Number.isInteger(pid) && pid > 0 && start.length <= 1 && start.every((tick) => Number.isInteger(tick) && tick > 0)) {
			try {
				process.kill(pid, 0);
				ok = true;
			} catch (error) {
				ok = (error as NodeJS.ErrnoException).code === "EPERM";
			}
			const started = tryProcessStart(pid);
			ok = ok && (start.length === 0 || started === undefined || started === start[0]);
		}
	} catch {
		return false;
	}
	if (!ok) fs.rmSync(file, { force: true });
	return ok;
}

/** Writes the AFK state file of `sessionId` holding this process's id and start time when `on`, else removes it. */
export function writeAfkState(agentDir: string, sessionId: string, on: boolean): void {
	const file = path.join(afkDir(agentDir), `${sessionId}.pid`);
	try {
		if (on) {
			fs.mkdirSync(afkDir(agentDir), { recursive: true });
			const temp = `${file}.tmp`;
			fs.writeFileSync(temp, [process.pid, tryProcessStart(process.pid)].filter(Boolean).join(" "));
			fs.renameSync(temp, file);
		} else fs.rmSync(file, { force: true });
	} catch {}
}

/** Whether a live process has an AFK state file. */
export function afkActive(agentDir: string): boolean {
	try {
		return fs.readdirSync(afkDir(agentDir)).filter((name) => name.endsWith(".pid")).map((name) => live(path.join(afkDir(agentDir), name))).includes(true);
	} catch {
		return false;
	}
}

/** `base` scaled by `factor` while a live process is AFK, rounded down to at least 1, else `base`. Ignores a `factor` that is not a positive number. */
export function afkScaled(base: number, factor: unknown, agentDir: string): number {
	return typeof factor === "number" && factor > 0 && afkActive(agentDir) ? Math.max(1, Math.floor(base * factor)) : base;
}

/** Keeps the state file of the session in step with `isAfk` before each run, given the run's prompt, when a message is queued during a run, given the messages queued since the last /afk, /back or AFK key, and at each turn end, session start and tree move, calling `onSwitch` with whether the user switched it and the context when AFK switches there and at each /afk, /back and AFK key, removes it at shutdown, blocks ask_user calls and shows AFK in the footer while the session is AFK, switches AFK with /afk, /back and the AFK key, and returns whether the session was AFK at the last of those. */
export function registerAfkState(pi: ExtensionAPI, agentDir: string, isAfk: (ctx: ExtensionContext, prompts: string[]) => boolean, onSwitch: (afk: boolean, byUser: boolean, ctx: ExtensionContext) => void = () => {}): () => boolean {
	let afk = false;
	let queued: string[] = [];
	const sync = (ctx: ExtensionContext, prompts: string[] = [], incoming: string[] = [], byUser = false) => {
		if (!ctx.hasPendingMessages()) queued = [];
		queued = [...queued, ...incoming];
		const now = isAfk(ctx, [...queued, ...prompts]);
		if (now !== afk || now) writeAfkState(agentDir, ctx.sessionManager.getSessionId(), now);
		ctx.ui.setStatus("afk", now ? "AFK" : undefined);
		if (now !== afk || byUser) onSwitch(now, byUser, ctx);
		afk = now;
	};
	const setAfk = (ctx: ExtensionContext, on: boolean, note = "") => {
		pi.appendEntry(AFK_MODE_ENTRY, { on });
		queued = [];
		sync(ctx, [], [], true);
		const content = on ? `The user is AFK. MUST read and follow the afk skill.${note ? ` Their note: ${note}` : ""}` : "The user is back. MUST follow the afk skill's Handover section, then stop following the afk skill.";
		pi.sendMessage({ customType: "afk-notice", content, display: true }, { triggerTurn: true, deliverAs: "steer" });
	};
	pi.registerCommand("afk", { description: "Turn AFK on: the agent works unattended and asks no questions", handler: async (args, ctx) => setAfk(ctx, true, args.trim()) });
	pi.registerCommand("back", { description: "Turn AFK off", handler: async (_args, ctx) => setAfk(ctx, false) });
	pi.registerShortcut(AFK_SHORTCUT, { description: "Toggle AFK", handler: async (ctx) => setAfk(ctx, !afk) });
	pi.on("session_start", (_event, ctx) => {
		const hidden = branchOf(ctx.sessionManager).flatMap((entry) => (entry.type === "custom" && entry.customType === HIDDEN_ENTRY ? [(entry.data as { hidden: string[] }).hidden] : [])).pop() ?? [];
		if (hidden.length) {
			pi.setActiveTools([...new Set([...pi.getActiveTools(), ...hidden])]);
			pi.appendEntry(HIDDEN_ENTRY, { hidden: [] });
		}
		sync(ctx);
	});
	pi.on("tool_call", (event) => (afk && AFK_BLOCKED.includes(event.toolName) ? { block: true, reason: "The user is AFK. Do not ask them. Decide yourself and follow the afk skill." } : undefined));
	pi.on("before_agent_start", (event, ctx) => sync(ctx, event.messageType === "user" ? [event.prompt] : []));
	pi.on("input", (event, ctx) => {
		if (event.streamingBehavior) sync(ctx, [], [event.text]);
	});
	pi.on("message_end", (event) => {
		if (event.message.role === "user") queued = queued.slice(1);
	});
	pi.on("turn_end", (_event, ctx) => sync(ctx));
	pi.on("session_tree", (_event, ctx) => sync(ctx));
	pi.on("session_shutdown", (_event, ctx) => {
		afk = false;
		writeAfkState(agentDir, ctx.sessionManager.getSessionId(), false);
	});
	return () => afk;
}
