// Lets a main session schedule its own wakeup: after a delay the saved prompt arrives as a follow-up message and starts a turn. Wakeups are saved in the session, so a resumed session restores them and an overdue one fires once on restore.
// Tools: schedule_wakeup
// Commands: /wakeups [cancel <id>] (lists the pending wakeups, or cancels one)
// Env: PI_CONTEXT_CHILD (a delegate, which gets no wakeup tool)
import { sendOrHold } from "../pi-context/pause/index.ts";
import { branchOf } from "../pi-context/branch.ts";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { detach } from "../core/detached.js";

const ENTRY_TYPE = "scheduled-wakeup";
const [MIN_DELAY_SECONDS, MAX_DELAY_SECONDS, MAX_PENDING] = [60, 3600, 10];
type Wakeup = { id: string; at: number; prompt: string; owner: string };
type WakeupData = { action: "add"; wakeup: Wakeup } | { action: "clear"; id: string };
type Entry = { type: string; customType?: string; data?: WakeupData };
const pendingWakeups = (entries: readonly Entry[], owner: string): Wakeup[] => {
	const pending = new Map<string, Wakeup>();
	for (const entry of entries) {
		if (entry.type !== "custom" || entry.customType !== ENTRY_TYPE || !entry.data) continue;
		if (entry.data.action === "clear") pending.delete(entry.data.id);
		else if (entry.data.wakeup.owner === owner) pending.set(entry.data.wakeup.id, entry.data.wakeup);
	}
	return [...pending.values()];
};
const clampedDelay = (delaySeconds: number | undefined, at: string | undefined): number => {
	const requested = at !== undefined ? (Date.parse(at) - Date.now()) / 1000 : delaySeconds;
	if (requested === undefined || Number.isNaN(requested)) throw new Error("Give delay_seconds or a readable at.");
	return Math.min(MAX_DELAY_SECONDS, Math.max(MIN_DELAY_SECONDS, requested));
};
const scheduleParameters = Type.Object({
	delay_seconds: Type.Optional(Type.Number({ description: `Seconds from now, clamped to ${MIN_DELAY_SECONDS}-${MAX_DELAY_SECONDS}. Give this or at` })),
	at: Type.Optional(Type.String({ description: "An absolute time such as an ISO 8601 timestamp, clamped the same way. Give this or delay_seconds" })),
	prompt: Type.Optional(Type.String({ description: "The message the wakeup sends to this session. Required unless cancel is given" })),
	cancel: Type.Optional(Type.String({ description: "The id of a pending wakeup to cancel, from an earlier schedule_wakeup result" })),
});
const cancelled = (cancel: (id: string) => boolean, id: string) => {
	if (!cancel(id)) throw new Error(`No pending wakeup ${id}.`);
	return { content: [{ type: "text" as const, text: `Wakeup ${id} cancelled.` }], details: {} };
};
function registerCommand(pi: ExtensionAPI, live: Map<string, Wakeup>, cancel: (id: string) => boolean) {
	pi.registerCommand("wakeups", {
		description: "List the pending wakeups, or cancel one: /wakeups [cancel <id>]",
		handler: async (args, ctx) => {
			const [verb, id] = args.trim().split(/\s+/);
			const lines = [...live.values()].sort((a, b) => a.at - b.at).map((w) => `${w.id} ${new Date(w.at).toISOString()} ${w.prompt}`);
			const text = verb === "cancel" && id ? (cancel(id) ? `Wakeup ${id} cancelled.` : `No pending wakeup ${id}.`) : lines.join("\n") || "No pending wakeups.";
			ctx.ui.notify(text, "info");
		},
	});
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_CONTEXT_CHILD) return;
	const timers = new Map<string, ReturnType<typeof setTimeout>>();
	const live = new Map<string, Wakeup>();
	let counter = 0;

	const forget = (id: string) => {
		clearTimeout(timers.get(id));
		timers.delete(id);
		live.delete(id);
	};
	const clearAll = () => [...live.keys()].forEach(forget);
	const settle = (id: string): boolean => {
		if (!live.has(id)) return false;
		forget(id);
		pi.appendEntry(ENTRY_TYPE, { action: "clear", id } satisfies WakeupData);
		return true;
	};
	const fire = (id: string) => {
		const wakeup = live.get(id);
		if (!wakeup || !settle(id)) return;
		sendOrHold(pi, { customType: ENTRY_TYPE, content: wakeup.prompt, display: true }, { deliverAs: "followUp", triggerTurn: true });
	};
	const arm = (wakeup: Wakeup) => {
		live.set(wakeup.id, wakeup);
		timers.set(wakeup.id, setTimeout(detach(() => fire(wakeup.id)), Math.max(0, wakeup.at - Date.now())));
	};
	const restore = (ctx: Pick<ExtensionContext, "sessionManager">) => {
		clearAll();
		const branch = branchOf(ctx.sessionManager) as unknown as Entry[];
		for (const wakeup of pendingWakeups(branch, ctx.sessionManager.getSessionId())) arm(wakeup);
	};

	pi.on("session_start", (_event, ctx) => restore(ctx));
	pi.on("session_tree", (_event, ctx) => restore(ctx));
	pi.on("session_shutdown", clearAll);

	pi.registerTool({
		name: "schedule_wakeup",
		label: "Schedule wakeup",
		description: `Come back to this session later: after the delay, the prompt arrives as a message and starts a turn. One-shot. At most ${MAX_PENDING} wakeups are pending. Pass cancel alone to cancel a pending wakeup.`,
		parameters: scheduleParameters,
		execute: async (_id, params, _signal, _update, ctx) => {
			if (params.cancel !== undefined) return cancelled(settle, params.cancel);
			if (params.prompt === undefined) throw new Error("Give prompt, or cancel with a wakeup id.");
			if (live.size >= MAX_PENDING) throw new Error(`${MAX_PENDING} wakeups are already pending. Cancel one with schedule_wakeup cancel first.`);
			const delay = clampedDelay(params.delay_seconds, params.at);
			const wakeup: Wakeup = { id: `w${Date.now().toString(36)}${(counter++).toString(36)}`, at: Date.now() + delay * 1000, prompt: params.prompt, owner: ctx.sessionManager.getSessionId() };
			pi.appendEntry(ENTRY_TYPE, { action: "add", wakeup } satisfies WakeupData);
			arm(wakeup);
			return { content: [{ type: "text", text: `Wakeup ${wakeup.id} set for ${new Date(wakeup.at).toISOString()} (in ${Math.round(delay)}s).` }], details: { id: wakeup.id } };
		},
	});

	registerCommand(pi, live, settle);
}
