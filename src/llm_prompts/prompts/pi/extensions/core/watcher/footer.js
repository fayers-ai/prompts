// The status bar line for the watchers, one entry per enabled watcher. Keep it free of pi imports.

/** @typedef {{ name: string, state: import("./state.js").WatcherStateCode, running: boolean, spent: number, found: number }} FooterRow */

const LABELS = { spent: "spent", off: "off", blocked: "blocked", dry: "dry run", on: "on" };

/** @param {FooterRow} row */
const entry = ({ name, state, running, spent, found }) => {
	const parts = [name, running ? "running" : state === "on" ? "" : LABELS[state], found ? `${found} found` : "", spent >= 0.005 ? `$${spent.toFixed(2)}` : ""];
	return parts.filter(Boolean).join(" ");
};

const MAX_WIDTH = 60;

/** @param {FooterRow} row */
const needsAttention = ({ state, running, found }) => running || found > 0 || state === "spent" || state === "blocked";

/**
 * The footer text listing each watcher that is running, has findings, spent its budget or is blocked, cut to a short width.
 * Undefined when none does, so a quiet setup adds nothing to the footer.
 * @param {FooterRow[]} rows
 */
export const watcherFooter = (rows) => {
	const shown = rows.filter((row) => row.state !== "off" && needsAttention(row));
	if (!shown.length) return undefined;
	const text = `watchers: ${shown.map(entry).join(", ")}`;
	return text.length > MAX_WIDTH ? `${text.slice(0, MAX_WIDTH - 3)}...` : text;
};
