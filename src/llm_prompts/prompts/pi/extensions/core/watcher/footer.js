// The watchers panel rows, one per watcher that needs attention. Keep it free of pi imports.

/** @typedef {{ name: string, state: import("./state.js").WatcherStateCode, running: boolean, spent: number, found: number }} FooterRow */

const LABELS = { spent: "spent", off: "off", blocked: "blocked", dry: "dry run", on: "on" };

/** One row text: what the watcher is doing or its finding count, then its spend when it has spent any. @param {FooterRow} row */
const text = ({ state, running, found, spent }) => [running ? "running" : found ? `${found} found` : LABELS[state], spent > 0 ? `$${spent.toFixed(4)}` : ""].filter(Boolean).join(" \u00b7 ");

/** @param {FooterRow} row */
const needsAttention = ({ state, running, found }) => running || found > 0 || state === "spent" || state === "blocked";

/**
 * The rows of the watchers panel, one labelled row per watcher that is running, has findings, spent its budget or is blocked.
 * Undefined when none does, so a quiet setup adds nothing.
 * @param {FooterRow[]} rows
 */
export const watcherPanelRows = (rows) => {
	const shown = rows.filter((row) => row.state !== "off" && needsAttention(row));
	if (!shown.length) return undefined;
	return shown.map((row) => ({ label: row.name, text: text(row) }));
};
