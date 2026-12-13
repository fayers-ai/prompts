// The status bar line for the watchers, one entry per enabled watcher. Keep it free of pi imports.

/** @typedef {{ name: string, state: import("./state.js").WatcherStateCode, running: boolean, spent: number, found: number }} FooterRow */

const LABELS = { spent: "spent", off: "off", blocked: "blocked", dry: "dry run", on: "on" };

/** One short entry: the name with its finding count, or its state when it has none. @param {FooterRow} row */
const entry = ({ name, state, running, found }) => [name, running ? "running" : found ? String(found) : LABELS[state]].join(" ");

/** @param {FooterRow} row */
const needsAttention = ({ state, running, found }) => running || found > 0 || state === "spent" || state === "blocked";

/**
 * The footer text listing each watcher that is running, has findings, spent its budget or is blocked.
 * Undefined when none does, so a quiet setup adds nothing to the footer.
 * @param {FooterRow[]} rows
 */
export const watcherFooter = (rows) => {
	const shown = rows.filter((row) => row.state !== "off" && needsAttention(row));
	if (!shown.length) return undefined;
	return `watchers: ${shown.map(entry).join(", ")}`;
};
