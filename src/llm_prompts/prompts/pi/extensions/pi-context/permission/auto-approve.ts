// Turns the permission system's auto-approve on when the user switches AFK on and off when the user switches AFK off unless it was on before AFK, records each switch in the session, and sets it from the branch's AFK state and recorded grant when a session starts or moves to another branch.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { branchOf } from "../branch.ts";

export const AUTO_APPROVE_ENTRY = "auto-approve";
const COMMAND = "/permission-system:auto-approve";
const STATUS_KEY = "pi-permission-system";

/** Whether the last switch this extension recorded turned auto-approve on for AFK, and whether it was already on. */
type AfkGrant = { afk: boolean; kept?: boolean };

/** Returns the handler to call when AFK switches, which turns auto-approve on or off when the user switched AFK, turns it on when the session reaches an AFK branch with the grant recorded, and turns it off when the session leaves an AFK branch. */
export function registerAutoApprove(pi: ExtensionAPI): (afk: boolean, byUser: boolean, ctx: ExtensionContext) => void {
	const send = (on: boolean) => {
		if (pi.getCommands().some((command) => command.name === COMMAND.slice(1))) void pi.sendUserMessage(`${COMMAND} ${on ? "on" : "off"}`, { expandPromptTemplates: true });
	};
	let active = false;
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
		if (on || (byUser ? granted : !afk)) send(on || kept);
	};
}
