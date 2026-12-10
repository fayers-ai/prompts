import fs from "node:fs";
import path from "node:path";
import { loadExtension, renderWidget, tempDir } from "../helpers.ts";

export const storedFile = (agentDir: string, sessionId: string) =>
	path.join(agentDir, "work", fs.readdirSync(path.join(agentDir, "work"), { recursive: true }).map(String).find((name) => name.endsWith(`${sessionId}.json`))!);

export async function load(maxWork = 2, agentDir = tempDir("work-agent"), pi?: object) {
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork }));
	const ext = await loadExtension("work", { agentDir, pi });
	const widgets: unknown[] = [];
	const cwd = tempDir("work-repo");
	const branch: object[] = [];
	const ctxFor = (sessionId: string) => ext.makeCtx({ cwd, ui: { notify: () => {}, setWidget: (_key: string, content?: unknown) => widgets.push(content) }, sessionManager: { getSessionId: () => sessionId, getBranch: () => branch } as any });
	const ctx = ctxFor("s1");
	const work = async (params: object, at = ctx) => (await ext.callTool("work", params, at)).content[0].text as string;
	/** Pins an ask to the user on the session branch, as the asks tool does. */
	const pin = (id = "a1") => branch.push({ type: "custom", customType: "pending-asks", data: { action: "add", id, text: id } });
	/** Presses the key that expands the collapsed widget. */
	const expand = () => ext.pi.shortcuts["ctrl+shift+l"].handler(ctx);
	return { ext, ctx, expand, ctxFor, work, pin, widgets, lastWidget: (width?: number) => renderWidget(widgets.at(-1), width), agentDir, cwd };
}
