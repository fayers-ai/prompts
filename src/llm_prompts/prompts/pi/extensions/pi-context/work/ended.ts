import fs from "node:fs";
import path from "node:path";
import type { ExtensionContext } from "@earendil-works/pi-coding-agent";
import { pidAlive } from "../registry.ts";
import { keysOf } from "./rows.ts";
import { fileOf, readFile, repoDir, type Status, type WorkFile } from "./store.ts";

type Session = Pick<ExtensionContext, "cwd" | "sessionManager">;

/** The open asks in the files of other sessions of the same repo that have ended (an earlier session of this process, or one whose process is gone), with their files. */
export function endedWork({ cwd, sessionManager }: Session): (WorkFile & { file: string })[] {
	const own = fileOf(cwd, sessionManager.getSessionId());
	const dir = repoDir(cwd);
	let names: string[] = [];
	try {
		names = fs.readdirSync(dir).filter((name) => name.endsWith(".json"));
	} catch {}
	return names
		.map((name) => path.join(dir, name))
		.filter((file) => file !== own)
		.map((file) => ({ file, ...readFile(file) }))
		.filter(({ pid, rows }) => (pid === process.pid || !pidAlive(pid)) && rows.some((row) => row.status !== "done"));
}

/** The line offering the open asks of ended sessions, or undefined when there are none. */
export function pickup(ctx: Session): string | undefined {
	const ended = endedWork(ctx).flatMap(({ rows }) => rows);
	if (!ended.length) return undefined;
	const doing = keysOf(ended, "doing");
	const rest = ["queued", "waiting"].map((status) => [status, keysOf(ended, status as Status)] as const).filter(([, keys]) => keys.length);
	const groups = [...(doing.length ? [`doing ${doing.join(", ")}`] : []), ...rest.map(([status, keys]) => `${status} ${keys.join(", ")}`)].join(" | ");
	return `Open work of ended sessions: ${groups}. MUST adopt each with \`work start\` or end it with \`work done\` or \`work drop\`, then start queued asks while a slot is free.`;
}
