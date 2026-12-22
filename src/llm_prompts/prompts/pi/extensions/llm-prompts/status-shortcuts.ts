// Answers the bare words status and asks, and the /status command, from git, the tracked work, the live forks and the pinned asks without a model call.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { listAsks, openAsks } from "../pending-asks.ts";
import { forkRegistry, type Run } from "../pi-context/registry.ts";
import { etaText } from "../pi-context/eta/key.ts";
import { readTable } from "../pi-context/eta/table.ts";
import { active, ownForks } from "../pi-context/work/rows.ts";
import { sessionWork, workCap, type WorkRow } from "../work.ts";
import { branchOf } from "../pi-context/branch.ts";
import { askRows, formatGit, GIT_STATUS_ARGS, group } from "../core/status.js";

type Fork = Pick<Run, "name" | "state" | "task" | "work" | "startedAt" | "turnsUsed" | "eta">;
type Ask = ReturnType<typeof openAsks>[number];

const liveForks = (): Fork[] => forkRegistry()?.live() ?? [];
const blockedForks = (): Fork[] => forkRegistry()?.all().filter((run) => run.state === "blocked" && run.unread) ?? [];
const forkText = ({ name, state, eta, turnsUsed, startedAt }: Fork) => {
	const words = [etaText(readTable(), eta, turnsUsed ?? 0, Date.now() - startedAt), eta && `type ${eta.key.type} from ${eta.key.typeSource}`].filter(Boolean).join(", ");
	return `${name} ${state}${words && ` ${words}`}`;
};
const line = (row: WorkRow) => `${row.key}: ${row.text}`;

/** The git line, a `work A/N` header, then the doing asks with their live forks, the queued asks, the asks and blocked forks that wait on the user with the pinned asks, and the asks that wait only on CI, review or merge when there are any. A fork goes under the ask named after it, else under each ask its task names. */
function formatStatus(porcelain: string | undefined, rows: WorkRow[], asks: Ask[], forks: Fork[], cap: number, blocked: Fork[] = []): string {
	const of = (status: WorkRow["status"]) => rows.filter((row) => row.status === status);
	const linked = new Set<Fork>();
	const doing = of("doing").map((row) => {
		const own = ownForks(row, rows, forks);
		for (const fork of own) linked.add(fork);
		return `${line(row)}${own.length ? ` (forks: ${own.map(forkText).join(", ")})` : ""}`;
	});
	return [
		`git: ${formatGit(porcelain)}`,
		`work ${active(rows)}/${cap}`,
		...group("doing", [...doing, ...forks.filter((fork) => !linked.has(fork)).map((fork) => `fork ${forkText(fork)}`)]),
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
		status: async (ctx) => formatStatus(await readGit(pi), sessionWork(ctx), openAsks(branch(ctx)), liveForks(), workCap(ctx), blockedForks()),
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
