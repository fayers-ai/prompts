// Turns the permission system's auto-approve on when the user switches AFK on and off when the user switches AFK off unless it was on before AFK, keeping it on for forwarded asks after /back until the forks live then finish, records each switch and each change to its scopes in the session, sets it from the branch's AFK state and recorded grant when a session starts or moves to another branch, and turns the branch's recorded scopes back on when a session starts, so a grant from the command or the config popup survives a reload or restart.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { branchOf } from "../branch.ts";

export const AUTO_APPROVE_ENTRY = "auto-approve";
const COMMAND = "/permission-system:auto-approve";
const STATUS_KEY = "pi-permission-system";
/** The entry that records which scopes are on after each change, as command arguments such as `own` or `agent reviewer`. */
export const SCOPES_ENTRY = "auto-approve-scopes";
/** The start of the note the permission system shows after each auto-approve command, followed by its scopes. */
const NOTE = "auto-approve: ";

/** Whether the last switch this extension recorded turned auto-approve on for AFK, and whether it was already on. */
type AfkGrant = { afk: boolean; kept?: boolean };

/** Returns the handler to call when AFK switches, which turns auto-approve on or off when the user switched AFK, keeps the forwarded scope on at /back until the forks `liveForks` names then have finished, checked at each agent end, turns it on when the session reaches an AFK branch with the grant recorded, and turns it off when the session leaves an AFK branch. */
export function registerAutoApprove(pi: ExtensionAPI, liveForks: () => string[] = () => []): (afk: boolean, byUser: boolean, ctx: ExtensionContext) => void {
	const send = (args: string) => {
		if (pi.getCommands().some((command) => command.name === COMMAND.slice(1))) void pi.sendUserMessage(`${COMMAND} ${args}`, { expandPromptTemplates: true });
	};
	let active = false;
	let held: string[] = [];
	let shutDown = false;
	pi.on("session_shutdown", () => {
		shutDown = true;
	});
	/** The command arguments that turn auto-approve on or off, holding the forwarded scope for the live forks when the user turned AFK off. */
	const argsFor = (on: boolean, byUser: boolean, afk: boolean) => {
		held = !on && byUser && !afk ? liveForks() : [];
		return on ? "on" : held.length ? "off own" : "off";
	};
	pi.on("agent_end", () => {
		if (!held.length || liveForks().some((id) => held.includes(id))) return;
		held = [];
		send("off forwarded");
	});
	pi.on("session_start", (_event, ctx) => {
		active = pi.getFlag("auto-approve") === true;
		shutDown = false;
		const recorded = () => branchOf(ctx.sessionManager).flatMap((entry) => (entry.type === "custom" && entry.customType === SCOPES_ENTRY ? [(entry.data as { scopes: string[] }).scopes] : [])).pop() ?? [];
		const record = (scopes: string[]) => {
			if (scopes.join() !== recorded().join()) pi.appendEntry(SCOPES_ENTRY, { scopes });
		};
		/** The scopes to record once the open dialogs close, unless the session shuts down first, as the config popup's toggle changes the status while its dialog is open and shows no note. */
		let pending: string[] | undefined;
		const dialogs = countDialogs(ctx.ui, () => {
			if (pending && !shutDown) record(pending);
			pending = undefined;
		});
		const setStatus = ctx.ui.setStatus.bind(ctx.ui);
		ctx.ui.setStatus = (key, text) => {
			if (key === STATUS_KEY && dialogs() > 0) pending = text === undefined ? [] : [...new Set([...recorded(), "own", "forwarded"])];
			if (key === STATUS_KEY) active = text !== undefined;
			setStatus(key, text);
		};
		const restore = recorded();
		let restoring = restore.length;
		const notify = ctx.ui.notify.bind(ctx.ui);
		ctx.ui.notify = (text, type) => {
			if (text.startsWith(NOTE) && restoring > 0) restoring--;
			else if (text.startsWith(NOTE)) record(scopesOf(text.slice(NOTE.length)));
			notify(text, type);
		};
		for (const scope of restore) send(`on ${scope}`);
	});
	return (afk, byUser, ctx) => {
		const last = branchOf(ctx.sessionManager).flatMap((entry) => (entry.type === "custom" && entry.customType === AUTO_APPROVE_ENTRY ? [entry.data as AfkGrant] : [])).pop();
		const granted = last?.afk === true;
		const kept = byUser && afk && !granted ? active : last?.kept === true;
		if (byUser && afk !== granted) pi.appendEntry(AUTO_APPROVE_ENTRY, { afk, kept } satisfies AfkGrant);
		const on = afk && (byUser || granted);
		if (on || (byUser ? granted : !afk)) send(argsFor(on || kept, byUser, afk));
	};
}

/** Wraps `ui.custom` to count the open dialogs, calling `settled` when the last one closes, and returns a reader of the count. */
function countDialogs(ui: ExtensionContext["ui"], settled: () => void): () => number {
	let open = 0;
	const custom = ui.custom.bind(ui);
	ui.custom = ((...args: Parameters<typeof custom>) => {
		open++;
		return Promise.resolve(custom(...args)).finally(() => {
			if (--open === 0) settled();
		});
	}) as typeof custom;
	return () => open;
}

/** The scopes a status note lists, such as `own (command), agent reviewer (command)`, as command arguments. */
function scopesOf(described: string): string[] {
	return described === "off" ? [] : described.split(", ").map((scope) => scope.replace(/ \([^)]*\)$/, ""));
}
