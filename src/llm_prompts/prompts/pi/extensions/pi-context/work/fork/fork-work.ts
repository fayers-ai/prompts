import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { linkMarkdown, openPrs, prsWaitable, resolveLink } from "../links.ts";
import { claimIssue } from "../claim/claim.ts";
import { withLockSync } from "./lock.ts";
import { readFile, writeFile } from "../store.ts";

export type ForkWorkParams = { action: string; key?: string; ref?: string; kind?: string; on?: string };

const ACTIONS = ["link", "unlink", "wait", "done"];

type Row = ReturnType<typeof readFile>["rows"][number];

/** Links or unlinks `link` on the ask's row. */
function changeLinks(row: Row, action: string, link: Awaited<ReturnType<typeof resolveLink>>): string {
	const others = (row.links ?? []).filter((own) => own.ref !== link.ref || own.kind !== link.kind);
	row.links = action === "link" ? [...others, row.links?.find((own) => !others.includes(own)) ?? link] : others;
	if (!row.links.length) delete row.links;
	row.unlinked = (row.unlinked ?? []).filter((ref) => ref !== link.ref).concat(action === "unlink" ? link.ref : []);
	if (!row.unlinked.length) delete row.unlinked;
	return `${action === "link" ? "linked" : "unlinked"} ${row.key} ${action === "link" ? "to" : "from"} ${linkMarkdown(link)}`;
}

/** Marks the row waiting on its PRs, or done. */
function settle(row: Row, params: ForkWorkParams): string {
	const own = row.key;
	if (params.action === "wait") {
		if (params.on !== "pr") throw new Error("a fork may only wait on pr. Waiting on the user is the lead's call: end with a reply that names the ask");
		if (!prsWaitable(row.links)) throw new Error(`${own} needs linked PRs that all read open or merged first: \`work link ${own} <ref>\``);
		row.status = "waiting";
		row.on = "pr";
		for (const link of row.links ?? []) link.seen = link.comments;
	} else {
		if (row.type !== "review" && openPrs(row.links).length) throw new Error(`${own} links open PR ${openPrs(row.links).join(", ")}: call work with action=wait, key=${own}, on=pr. The ask ends by itself when the PR merges`);
		row.status = "done";
		delete row.on;
		delete row.closeout;
	}
	row.at = Date.now();
	return params.action === "done" ? `done ${own}.` : `waiting on CI, review or merge: ${own}.`;
}

/** Applies a fork's `work` call to the ask it staffs in the lead's ask file `file`, under the file's lock. Throws for any other ask or action. */
export async function forkWork(file: string, own: string, params: ForkWorkParams, cwd: string): Promise<string> {
	if (!ACTIONS.includes(params.action)) throw new Error(`a fork may only use work link, unlink, wait on pr and done on its own ask, not ${params.action}. The lead adds, drops, moves and starts asks`);
	if (params.key !== own) throw new Error(`a fork may change only its own ask ${own}, not ${params.key ?? "none"}`);
	const linking = params.action === "link" || params.action === "unlink";
	if (linking && !params.ref) throw new Error(`${params.action} needs ref`);
	const link = linking && params.ref ? await resolveLink(params.ref, params.kind, cwd) : undefined;
	return withLockSync(file, () => {
		const rows = readFile(file).rows;
		const row = rows.find((candidate) => candidate.key === own);
		if (!row) throw new Error(`unknown ask "${own}": the lead may have dropped it`);
		const text = link ? changeLinks(row, params.action, link) : settle(row, params);
		if (link && params.action === "link") claimIssue(file, link, () => writeFile(file, rows, readFile(file).pid));
		else writeFile(file, rows, readFile(file).pid);
		return text;
	});
}

/** Gives a fork that staffs an ask (PI_CONTEXT_WORK_FILE and PI_CONTEXT_WORK_KEY name it) a `work` tool limited to that ask. */
export function registerForkWork(pi: ExtensionAPI): void {
	const file = process.env.PI_CONTEXT_WORK_FILE;
	const own = process.env.PI_CONTEXT_WORK_KEY;
	if (!file || !own) return;
	pi.registerTool({
		name: "work",
		label: "Work",
		description: `Change the ask you staff, ${own}. link <key> <ref> [kind] links it to a GitHub PR or issue, unlink <key> <ref> removes a link, wait <key> on pr marks it waiting only on its linked PRs' CI, review or merge, and done <key> ends it while no linked PR is open. You cannot change any other ask or add, drop or move asks.`,
		parameters: Type.Object({
			action: Type.Union([Type.Literal("link"), Type.Literal("unlink"), Type.Literal("wait"), Type.Literal("done")]),
			key: Type.String({ description: `Your ask: ${own}` }),
			ref: Type.Optional(Type.String({ description: "For link and unlink: a GitHub PR or issue URL, owner/repo#N, or any other ticket or URL" })),
			kind: Type.Optional(Type.Union([Type.Literal("pr"), Type.Literal("issue")], { description: "For owner/repo#N: whether N is a PR or an issue. Read from GitHub when left out" })),
			on: Type.Optional(Type.Literal("pr", { description: "For wait: pr" })),
		}),
		async execute(_id, params, _signal, _onUpdate, ctx) {
			return { content: [{ type: "text" as const, text: await forkWork(file, own, params, ctx.cwd) }], details: undefined };
		},
	});
}
