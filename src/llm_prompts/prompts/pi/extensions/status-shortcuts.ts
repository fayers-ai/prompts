// Answers the bare words status and asks, and the /status command, from git, the tracked work, the live forks and the pinned asks without a model call.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { listAsks, openAsks } from "./pending-asks.ts";
import { maxWork } from "./pi-context/fork.ts";
import { forkRegistry } from "./pi-context/registry.ts";
import { ownForks } from "./pi-context/work/rows.ts";
import { sessionWork, type WorkRow } from "./work.ts";
import { branchOf } from "./pi-context/branch.ts";
import { askRows, formatGit, GIT_STATUS_ARGS, group } from "./core/status.js";

type Fork = { name: string; state: string; task: string };
type Ask = ReturnType<typeof openAsks>[number];

const liveForks = (): Fork[] => forkRegistry()?.live() ?? [];
const blockedForks = (): Fork[] => forkRegistry()?.all().filter((run) => run.state === "blocked" && run.unread) ?? [];
const line = (row: WorkRow) => `${row.key}: ${row.text}`;

/** The git line, a `work A/N` header, then the doing asks with their live forks, the queued asks, the asks and blocked forks that wait on the user with the pinned asks, and the asks that wait only on CI, review or merge when there are any. A fork goes under the ask named after it, else under each ask its task names. */
function formatStatus(porcelain: string | undefined, rows: WorkRow[], asks: Ask[], forks: Fork[], cwd: string, blocked: Fork[] = []): string {
	const of = (status: WorkRow["status"]) => rows.filter((row) => row.status === status);
	const linked = new Set<Fork>();
	const doing = of("doing").map((row) => {
		const own = ownForks(row, rows, forks);
		for (const fork of own) linked.add(fork);
		return `${line(row)}${own.length ? ` (forks: ${own.map(({ name, state }) => `${name} ${state}`).join(", ")})` : ""}`;
	});
	return [
		`git: ${formatGit(porcelain)}`,
		`work ${of("doing").length}/${maxWork(undefined, cwd)}`,
		...group("doing", [...doing, ...forks.filter((fork) => !linked.has(fork)).map(({ name, state }) => `fork ${name} ${state}`)]),
		...group("queued", of("queued").map(line)),
		...group("waiting on you", [...of("waiting").filter((row) => !row.on).map(line), ...blocked.map(({ name }) => `fork ${name} blocked-on-user`), ...askRows(asks)]),
		...(of("waiting").some((row) => row.on) ? group("waiting on CI, review or merge", of("waiting").filter((row) => row.on).map(line)) : []),
	].join("\n");
}

async function readGit(pi: ExtensionAPI): Promise<string | undefined> {
	try {
		const [command, ...args] = GIT_STATUS_ARGS;
		const result = await pi.exec(command, args);
		return result.code === 0 ? result.stdout : undefined;
	} catch {
		return undefined;
	}
}

export default function (pi: ExtensionAPI) {
	const branch = (ctx: ExtensionContext) => branchOf(ctx.sessionManager) as never;
	const views: Record<string, (ctx: ExtensionContext) => Promise<string>> = {
		status: async (ctx) => formatStatus(await readGit(pi), sessionWork(ctx), openAsks(branch(ctx)), liveForks(), ctx.cwd, blockedForks()),
		asks: async (ctx) => listAsks(branch(ctx)),
	};

	pi.registerCommand("status", { description: "Show git, the work asks, the live forks and the pinned asks", handler: async (_args, ctx) => ctx.ui.notify(await views.status(ctx), "info") });

	pi.on("input", async (event, ctx) => {
		const name = /^(status|asks)\??$/i.exec(event.text.trim())?.[1].toLowerCase();
		if (!name || event.source === "extension" || !ctx.hasUI) return undefined;
		ctx.ui.notify(await views[name](ctx), "info");
		return { action: "handled" as const };
	});
}
