import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { linkMarkdown, openPrs, resolveLink } from "../links.ts";
import { readFile, writeFile, type WorkRow } from "../store.ts";

const ACTIONS = ["link", "unlink", "wait", "done"];

type Params = { action: string; key?: string; ref?: string; kind?: string; on?: string };

/** Links or unlinks `params.ref` on the ask `row`, and returns the reply line. */
async function relink(row: WorkRow, params: Params, cwd: string, own: string): Promise<string> {
	if (!params.ref) throw new Error(`${params.action} needs ref`);
	const resolved = resolveLink(params.ref, params.kind ?? row.links?.find((link) => link.ref === params.ref)?.kind, cwd);
	const link = resolved instanceof Promise ? await resolved : resolved;
	const others = (row.links ?? []).filter((held) => held.ref !== link.ref || held.kind !== link.kind);
	const adding = params.action === "link";
	row.links = adding ? [...others, link] : others;
	if (!row.links.length) delete row.links;
	row.unlinked = (row.unlinked ?? []).filter((ref) => ref !== link.ref).concat(adding ? [] : link.ref);
	if (!row.unlinked.length) delete row.unlinked;
	return `${adding ? "linked" : "unlinked"} ${own} ${adding ? "to" : "from"} ${linkMarkdown(link)}`;
}

/** Waits or ends the ask `row`, and returns the reply line. */
function settle(row: WorkRow, params: Params, own: string): string {
	if (params.action === "wait") {
		if (params.on !== "pr") throw new Error("a fork may only wait on pr: pass on pr");
		if (!(row.links ?? []).some((link) => link.kind === "pr")) throw new Error(`${own} has no linked PR to wait on: link it first`);
		Object.assign(row, { status: "waiting", on: "pr", at: Date.now() });
		return `waiting on CI, review or merge: ${own}.`;
	}
	const open = openPrs(row.links);
	if (open.length) throw new Error(`${own} has open PRs: ${open.join(", ")}. Use wait on pr`);
	Object.assign(row, { status: "done", at: Date.now() });
	return `done: ${own}.`;
}

/** Registers the work tool of a fork that staffs an ask (PI_CONTEXT_WORK_FILE and PI_CONTEXT_WORK_KEY name the lead's ask file and its ask): it links, unlinks, waits on a PR and ends that one ask. */
export function registerForkWork(pi: ExtensionAPI): void {
	const file = process.env.PI_CONTEXT_WORK_FILE;
	const own = process.env.PI_CONTEXT_WORK_KEY;
	if (!file || !own) return;
	pi.registerTool({
		name: "work",
		label: "Work",
		description: `Manage the work ask ${own} that you staff: link <key> <ref> [kind] links a PR, issue or URL, unlink <key> <ref> removes a link, wait <key> on pr marks the ask waiting on its linked PRs' CI, review or merge, done <key> ends it and fails while a linked PR is open. Only ask ${own}. The lead adds, drops and moves asks.`,
		parameters: Type.Object({
			action: Type.String({ description: "Any of add, start, drop, move, list is refused. Use link, unlink, wait or done" }),
			key: Type.Optional(Type.String({ description: `The ask key, ${own}` })),
			ref: Type.Optional(Type.String({ description: "For link and unlink: the PR, issue or URL" })),
			kind: Type.Optional(Type.String({ description: "For link: the kind of the ref when it is not a GitHub PR or issue" })),
			on: Type.Optional(Type.String({ description: "For wait: pr" })),
		}),
		async execute(_id, params, _signal, _update, ctx) {
			if (!ACTIONS.includes(params.action)) throw new Error(`a fork may only link, unlink, wait or done on its own ask ${own}`);
			if ((params.key ?? own) !== own) throw new Error(`a fork may touch only its own ask ${own}, not ${params.key}`);
			const { rows, pid } = readFile(file);
			const row = rows.find((candidate) => candidate.key === own);
			if (!row) throw new Error(`ask ${own} is gone`);
			const line = params.action === "link" || params.action === "unlink" ? await relink(row, params, ctx.cwd, own) : settle(row, params, own);
			writeFile(file, rows, pid);
			return { content: [{ type: "text" as const, text: line }], details: {} };
		},
	});
}
