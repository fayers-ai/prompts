// Writes live-sessions/<pid>.json under the pi agent directory while an interactive session runs, so other local tools can find it. Only terminal UI sessions register, not print or RPC ones.
// Config: none
// Env: PI_CODING_AGENT_DIR (moves the agent directory that holds live-sessions)
import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const DIR_NAME = "live-sessions";
const START_TIME_FIELD = 19;

const procStart = (): string | undefined => {
	try {
		const field = fs.readFileSync(`/proc/${process.pid}/stat`, "utf8").split(")").pop()?.trim().split(/\s+/)[START_TIME_FIELD];
		return field && /^\d+$/.test(field) ? field : undefined;
	} catch {
		return undefined;
	}
};

const describe = (ctx: ExtensionContext, name: string | undefined, start: string | undefined, status: string, statusUpdatedAt: number) => {
	const sessionFile = ctx.sessionManager.getSessionFile();
	return {
		pid: process.pid,
		...(start ? { procStart: start } : {}),
		sessionId: ctx.sessionManager.getSessionId(),
		...(sessionFile ? { sessionFile } : {}),
		cwd: ctx.cwd,
		status,
		statusUpdatedAt,
		...(name ? { name } : {}),
	};
};

export default function (pi: ExtensionAPI) {
	let status: "busy" | "idle" = "idle";
	let statusUpdatedAt = Date.now();
	let latest: ExtensionContext | undefined;
	let file: string | undefined;
	const start = procStart();

	const remove = () => {
		try {
			if (file) fs.rmSync(file, { force: true });
		} catch {}
		file = undefined;
	};

	const write = () => {
		const ctx = latest;
		if (ctx?.mode !== "tui") return;
		try {
			const dir = path.join(getAgentDir(), DIR_NAME);
			const target = path.join(dir, `${process.pid}.json`);
			const body = describe(ctx, pi.getSessionName(), start, status, statusUpdatedAt);
			fs.mkdirSync(dir, { recursive: true });
			const temp = `${target}.${process.pid}.tmp`;
			fs.writeFileSync(temp, JSON.stringify(body));
			fs.renameSync(temp, target);
			file = target;
		} catch {}
	};

	const setStatus = (next: "busy" | "idle", ctx: ExtensionContext) => {
		latest = ctx;
		status = next;
		statusUpdatedAt = Date.now();
		write();
	};

	pi.on("session_start", (_event, ctx) => {
		latest = ctx;
		status = "idle";
		statusUpdatedAt = Date.now();
		write();
	});
	pi.on("session_info_changed", (_event, ctx) => {
		latest = ctx;
		write();
	});
	pi.on("agent_start", (_event, ctx) => setStatus("busy", ctx));
	pi.on("agent_settled", (_event, ctx) => setStatus("idle", ctx));
	process.once("exit", remove);
	pi.on("session_shutdown", () => {
		remove();
		process.off("exit", remove);
	});
}
