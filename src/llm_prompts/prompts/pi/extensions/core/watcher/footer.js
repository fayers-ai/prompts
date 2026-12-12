// The status bar line for the watchers, one entry per enabled watcher. Keep it free of pi imports.

/** @typedef {{ name: string, state: import("./state.js").WatcherStateCode, running: boolean, spent: number, found: number }} FooterRow */

const LABELS = { spent: "budget spent", off: "off", blocked: "blocked", dry: "dry run", on: "on" };

/** @param {FooterRow} row */
const entry = ({ name, state, running, spent, found }) => {
	const parts = [name, running ? "running" : LABELS[state], found ? `${found} found` : "", spent >= 0.005 ? `$${spent.toFixed(2)}` : ""];
	return parts.filter(Boolean).join(" ");
};

/**
 * The footer text listing each watcher that is not off with its state, spend and findings, or undefined when none is.
 * @param {FooterRow[]} rows
 */
export const watcherFooter = (rows) => {
	const shown = rows.filter(({ state }) => state !== "off");
	return shown.length ? `watchers: ${shown.map(entry).join(", ")}` : undefined;
};
