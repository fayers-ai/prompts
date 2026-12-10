// Collapses the work widget to one summary line, as the forks widget does, and expands it with a key. Key: ctrl+shift+l.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { DOT } from "../../panel.ts";
import { shownStatus } from "../rows.ts";
import type { WorkRow } from "../store.ts";

export const WORK_COLLAPSE_SHORTCUT = "ctrl+shift+l";

/** The CI states of a linked PR that need the lead's attention, named on the collapsed line. */
const FAILED = new Set(["ci-failed", "ci-cancelled"]);

const named = (rows: WorkRow[], test: (row: WorkRow) => boolean) => rows.filter(test).map((row) => row.key);

/** The meta of the collapsed widget: the cap, the queued and waiting counts, the asks waiting on approval and the asks with failed CI by key, and the key that expands it. */
export function collapsedMeta(rows: WorkRow[], cap: string): string {
	const count = (status: string) => rows.filter((row) => shownStatus(row) === status).length;
	const approval = named(rows, (row) => shownStatus(row) === "approval");
	const failed = named(rows, (row) => row.status !== "done" && !!row.links?.some((link) => FAILED.has(link.state ?? "")));
	const parts = [
		cap,
		count("queued") ? `${count("queued")} queued` : "",
		count("waiting") ? `${count("waiting")} waiting` : "",
		approval.length ? `${approval.length} approval: ${approval.join(", ")}` : "",
		failed.length ? `ci failed: ${failed.join(", ")}` : "",
		`${WORK_COLLAPSE_SHORTCUT} expands`,
	];
	return parts.filter(Boolean).join(DOT);
}

/** Registers the key that expands or collapses the work widget, then calls `redraw` with the context of the key press. Returns whether the widget is expanded. */
export function registerWorkCollapse(pi: ExtensionAPI, redraw: (ctx: ExtensionContext) => void): () => boolean {
	let expanded = false;
	pi.registerShortcut(WORK_COLLAPSE_SHORTCUT, {
		description: "Collapse or expand the work list",
		handler: (ctx) => {
			expanded = !expanded;
			redraw(ctx);
		},
	});
	return () => expanded;
}
