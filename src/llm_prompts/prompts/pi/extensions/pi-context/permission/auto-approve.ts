// Turns the permission system's auto-approve on when the user switches AFK on and off when the user switches AFK off unless it was on before AFK, keeping it on for forwarded asks after /back until the forks live then finish, records each switch in the session, and sets it from the branch's AFK state and recorded grant when a session starts or moves to another branch.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { branchOf } from "../branch.ts";

export const AUTO_APPROVE_ENTRY = "auto-approve";
const COMMAND = "/permission-system:auto-approve";
const STATUS_KEY = "pi-permission-system";

/** Whether the last switch this extension recorded turned auto-approve on for AFK, and whether it was already on. */
type AfkGrant = { afk: boolean; kept?: boolean };

/** Returns the handler to call when AFK switches, which turns auto-approve on or off when the user switched AFK, keeps the forwarded scope on at /back until the forks `liveForks` names then have finished, checked at each agent end, turns it on when the session reaches an AFK branch with the grant recorded, and turns it off when the session leaves an AFK branch. */
export function registerAutoApprove(pi: ExtensionAPI, liveForks: () => string[] = () => []): (afk: boolean, byUser: boolean, ctx: ExtensionContext) => void {
	const send = (args: string) => {
		if (pi.getCommands().some((command) => command.name === COMMAND.slice(1))) void pi.sendUserMessage(`${COMMAND} ${args}`, { expandPromptTemplates: true });
	};
	let active = false;
	let held: string[] = [];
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
		const setStatus = ctx.ui.setStatus.bind(ctx.ui);
		ctx.ui.setStatus = (key, text) => {
			if (key === STATUS_KEY) active = text !== undefined;
			setStatus(key, text);
		};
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
