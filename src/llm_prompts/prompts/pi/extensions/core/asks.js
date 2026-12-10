// Shared by the pi extension and the Claude Code mod: the log of pinned asks and the rules of the asks tool. Keep it free of pi and Claude Code imports.

/** @typedef {{ title: string, description?: string }} AskOption */
/** @typedef {{ action: "add" | "resolve", id?: string, text?: string, options?: AskOption[] }} AskEvent */
/** @typedef {{ id: string, text: string, options?: AskOption[] }} Ask */

/**
 * The asks added and not yet resolved, oldest first.
 * @param {AskEvent[]} events
 * @returns {Ask[]}
 */
export function openAsks(events) {
	/** @type {Map<string, Ask>} */
	const open = new Map();
	for (const { action, id, text, options } of events) {
		if (!id) continue;
		if (action === "add") open.set(id, { id, text: text ?? "", options });
		else open.delete(id);
	}
	return [...open.values()];
}

/**
 * One `<id>: <text>` line per ask.
 * @param {Ask[]} asks
 * @returns {string[]}
 */
export const askLines = (asks) => asks.map((ask) => `${ask.id}: ${ask.text}`);

/**
 * The open asks, one per line.
 * @param {AskEvent[]} events
 */
export const listAsks = (events) => askLines(openAsks(events)).join("\n") || "no pending asks";

/**
 * Check an asks tool call against the log and build the event it appends. Resolving an ask already resolved appends no event.
 * @param {AskEvent[]} events
 * @param {AskEvent} call
 * @returns {{ event?: AskEvent & { id: string }, confirmation: string }}
 * @throws {Error} where the call is invalid
 */
export function askEvent(events, { action, id = "", text, options }) {
	if (action === "add") {
		if (!text) throw new Error("add needs text");
		if (id) throw new Error("add assigns its own id: drop id, and resolve with the id that add returns");
		const newId = `a${events.filter((event) => event.action === "add").length + 1}`;
		return { event: { action, id: newId, text, ...(options?.length && { options }) }, confirmation: `ask ${newId} pinned` };
	}
	if (options) throw new Error("options are only for add");
	const open = openAsks(events).map((ask) => ask.id);
	if (!open.includes(id)) {
		if (events.some((event) => event.action === "add" && event.id === id)) return { confirmation: `ask ${id} already resolved` };
		throw new Error(`unknown ask "${id}". Open asks: ${open.join(", ") || "none"}`);
	}
	return { event: { action, id }, confirmation: `ask ${id} resolved` };
}

/**
 * Check a `/answer <id> <text>` call against the log. It builds the event that resolves the ask and the message that carries the answer.
 * @param {AskEvent[]} events
 * @param {string} args
 * @returns {{ event: AskEvent & { id: string }, message: string }}
 * @throws {Error} where there is no open ask, the id is unknown or the text is missing
 */
export function answerEvent(events, args) {
	const open = openAsks(events);
	if (!open.length) throw new Error("no pending asks");
	const [, id = "", text = ""] = args.trim().match(/^(\S*)\s*([\s\S]*)$/) ?? [];
	if (!id || !text) throw new Error(`usage: /answer <id> <text>. Open asks: ${askLines(open).join(" | ")}`);
	if (!open.some((ask) => ask.id === id)) throw new Error(`unknown ask "${id}". Open asks: ${open.map((ask) => ask.id).join(", ")}`);
	return { event: { action: "resolve", id }, message: `Answer to ${id}: ${text}` };
}
