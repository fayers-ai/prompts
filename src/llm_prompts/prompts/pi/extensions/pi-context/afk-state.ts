// Records which pi sessions are AFK as files in `pi-context/afk` of the pi agent directory, which scale the fork and review limits by `afkFactor` of `pi-context/forks.json` while a live process has one. A session's own file raises only that session's work limit. It blocks ask_user calls in a session and shows AFK in its footer while it is AFK. The AFK notice carries the afk skill text unless the session context already holds it. It also blocks ask_user in a headless session, which stays off AFK and gets a headless notice and auto-approve at its first prompt, unless /afk or /back already set AFK.
// Commands: /afk [note] (turn AFK on), /back (turn AFK off), ctrl+shift+y (toggle AFK)
// Env: PI_CONTEXT_HEADLESS (1 marks a session with a UI, such as an rpc client no user watches, as headless)
import fs from "node:fs";
import path from "node:path";
import type { ExtensionAPI, ExtensionCommandContext, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { branchOf } from "./branch.ts";
import { isHeadless } from "./headless/mode.ts";
import { processStart } from "./registry.ts";
import { giveSkill } from "./seen/skill.ts";
import { stateDir } from "./state/dir.ts";

const afkDir = (agentDir: string) => stateDir(agentDir, "afk");
const HIDDEN_ENTRY = "afk-hidden";
const AFK_BLOCKED = ["ask_user"];
export const AFK_MODE_ENTRY = "afk-mode";
export const NOTICE_TYPE = "afk-notice";
const AFK_SHORTCUT = "ctrl+shift+y";
const HEADLESS_ENTRY = "headless-notice";
const HEADLESS_NOTICE = "This session has no UI, and no user is watching it. No user reads it until it ends, so its last message is its whole output. MUST NOT ask the user anything. Decide each choice yourself. MUST NOT take on work beyond the given task, such as open work, follow-ups, or the session-start and session-end skills.";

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
			const started = processStart(pid);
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
			fs.writeFileSync(temp, [process.pid, processStart(process.pid)].filter(Boolean).join(" "));
			fs.renameSync(temp, file);
		} else fs.rmSync(file, { force: true });
	} catch {}
}

/** Whether a live process has an AFK state file, or the one of `sessionId` when given. */
export function afkActive(agentDir: string, sessionId?: string): boolean {
	try {
		return fs.readdirSync(afkDir(agentDir)).filter((name) => (sessionId === undefined ? name.endsWith(".pid") : name === `${sessionId}.pid`)).map((name) => live(path.join(afkDir(agentDir), name))).includes(true);
	} catch {
		return false;
	}
}

/** `base` scaled by `factor` while a live process is AFK, rounded down to at least 1, else `base`. Ignores a `factor` that is not a positive number. */
export function afkScaled(base: number, factor: unknown, agentDir: string): number {
	return typeof factor === "number" && factor > 0 && afkActive(agentDir) ? Math.max(1, Math.floor(base * factor)) : base;
}

/** Keeps the state file of the session in step with `isAfk` before each run, given the run's prompt, when a message is queued during a run, given the messages queued since the last /afk, /back or AFK key, and at each turn end, session start and tree move, calling `onSwitch` with whether the user switched it and the context when AFK switches there and at each /afk, /back and AFK key, removes it at shutdown except a reload, blocks ask_user calls and shows AFK in the footer while the session is AFK, switches AFK with /afk, /back and the AFK key, and returns whether the session was AFK at the last of those. */
export function registerAfkState(pi: ExtensionAPI, agentDir: string, isAfk: (ctx: ExtensionContext, prompts: string[]) => boolean, onSwitch: (afk: boolean, byUser: boolean, ctx: ExtensionContext) => void = () => {}): () => boolean {
	let afk = false;
	let queued: string[] = [];
	const sync = (ctx: ExtensionContext, prompts: string[] = [], incoming: string[] = [], byUser = false, userPrompt = false) => {
		if (!ctx.hasPendingMessages()) queued = [];
		queued = [...queued, ...incoming];
		const now = isAfk(ctx, [...queued, ...prompts]);
		if (now !== afk || now) writeAfkState(agentDir, ctx.sessionManager.getSessionId(), now);
		ctx.ui.setStatus("afk", now ? "AFK" : undefined);
		if (now !== afk || byUser) onSwitch(now, byUser || (userPrompt && now), ctx);
		afk = now;
	};
	const setAfk = (ctx: ExtensionContext, on: boolean, note = "") => {
		pi.appendEntry(AFK_MODE_ENTRY, { on });
		queued = [];
		sync(ctx, [], [], true);
		const lead = on ? `The user is AFK. MUST read and follow the afk skill.${note ? ` Their note: ${note}` : ""}` : "The user is back. MUST follow the afk skill's Handover section, then stop following the afk skill.";
		const content = giveSkill(ctx.sessionManager, agentDir, "afk", lead);
		pi.sendMessage({ customType: NOTICE_TYPE, content, display: true }, { triggerTurn: true, deliverAs: "steer" });
	};
	/** Switches AFK from a command, then waits for its notice turn where there is no UI, so print and JSON mode do not exit first. */
	const command = async (ctx: ExtensionCommandContext, on: boolean, note = "") => {
		setAfk(ctx, on, note);
		if (!ctx.hasUI) await ctx.waitForIdle();
	};
	pi.registerCommand("afk", { description: "Turn AFK on: the agent works unattended and asks no questions", handler: (args, ctx) => command(ctx, true, args.trim()) });
	pi.registerCommand("back", { description: "Turn AFK off", handler: (_args, ctx) => command(ctx, false) });
	pi.registerShortcut(AFK_SHORTCUT, { description: "Toggle AFK", handler: async (ctx) => setAfk(ctx, !afk) });
	pi.on("session_start", (_event, ctx) => {
		const hidden = branchOf(ctx.sessionManager).flatMap((entry) => (entry.type === "custom" && entry.customType === HIDDEN_ENTRY ? [(entry.data as { hidden: string[] }).hidden] : [])).pop() ?? [];
		if (hidden.length) {
			pi.setActiveTools([...new Set([...pi.getActiveTools(), ...hidden])]);
			pi.appendEntry(HIDDEN_ENTRY, { hidden: [] });
		}
		sync(ctx);
	});
	pi.on("tool_call", (event, ctx) => (AFK_BLOCKED.includes(event.toolName) && (afk || isHeadless(ctx)) ? { block: true, reason: afk ? "The user is AFK. Do not ask them. Decide yourself and follow the afk skill." : "No user watches this session. Do not ask. Decide yourself." } : undefined));
	pi.on("before_agent_start", (event, ctx) => {
		const user = event.messageType === "user";
		sync(ctx, user ? [event.prompt] : [], [], false, user);
		if (!isHeadless(ctx) || !user || afk || branchOf(ctx.sessionManager).some((entry) => entry.type === "custom" && (entry.customType === AFK_MODE_ENTRY || entry.customType === HEADLESS_ENTRY))) return;
		pi.appendEntry(HEADLESS_ENTRY, {});
		onSwitch(true, true, ctx);
		return { message: { customType: NOTICE_TYPE, content: HEADLESS_NOTICE, display: true } };
	});
	pi.on("input", (event, ctx) => {
		if (event.streamingBehavior) sync(ctx, [], [event.text]);
	});
	pi.on("message_end", (event) => {
		if (event.message.role === "user") queued = queued.slice(1);
	});
	pi.on("turn_end", (_event, ctx) => sync(ctx));
	pi.on("session_tree", (_event, ctx) => sync(ctx));
	pi.on("session_shutdown", (event, ctx) => {
		if (event.reason === "reload") return;
		afk = false;
		writeAfkState(agentDir, ctx.sessionManager.getSessionId(), false);
	});
	return () => afk;
}
