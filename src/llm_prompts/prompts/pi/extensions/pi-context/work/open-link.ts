import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { originRepo } from "./issue-note.ts";
import { parseLink } from "./links.ts";
import { fileOf, readFile, writeFile } from "./store.ts";

const OPEN_CALL = /\bcontribute\s+open\b/;
const REPO_FLAG = /--repo[ =](\S+)/;
const OPENED = /#(\d+): opened as a draft/;

/** The `owner/repo#N` of the PR a `contribute open` call printed, or undefined. */
export function openedPr(command: string, output: string, cwd: string): string | undefined {
	const number = OPEN_CALL.test(command) ? OPENED.exec(output)?.[1] : undefined;
	const repo = REPO_FLAG.exec(command)?.[1] ?? originRepo(cwd);
	return number && repo ? `${repo}#${number}` : undefined;
}

/** Links a PR that `contribute open` opens to the one doing ask, so the ask stays open until the PR merges or closes. With none or several doing asks the PR stays unlinked, and the result tells main to start an owner for it. */
export function useOpenLinks(pi: ExtensionAPI, onLinked: (ctx: ExtensionContext) => void): void {
	pi.on("tool_result", (event, ctx) => {
		if (event.toolName !== "bash" || event.isError) return;
		const text = event.content.flatMap((part) => (part.type === "text" ? [part.text] : [])).join("\n");
		const ref = openedPr(String(event.input.command ?? ""), text, ctx.cwd);
		const file = fileOf(ctx.cwd, ctx.sessionManager.getSessionId());
		const rows = readFile(file).rows;
		const doing = rows.filter((row) => row.status === "doing");
		if (!ref) return;
		if (doing.length !== 1) return { content: [...event.content, { type: "text" as const, text: `\n${ref} has no owner: start a fork on its branch now, and keep it until it merges.` }] };
		if (doing[0].links?.some((link) => link.ref === ref)) return;
		doing[0].links = [...(doing[0].links ?? []), parseLink(ref, "pr")];
		writeFile(file, rows);
		onLinked(ctx);
	});
}
