import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { Link } from "./links.ts";

const DONE_KEEP_MS = 24 * 60 * 60 * 1000;
export const STATUSES = ["doing", "queued", "waiting"] as const;

export type Status = (typeof STATUSES)[number] | "done";
/** A waiting ask waits on the user, or with `on: "pr"` only on its PR's CI, review or merge. A doing ask with `closeout` was restarted from waiting to finish it, and does not count toward the cap. */
export type WorkRow = { key: string; text: string; task?: string; type?: string; status: Status; at: number; on?: "pr"; closeout?: true; moved?: true; links?: Link[]; unlinked?: string[]; target?: string; discovered?: true };
export type WorkFile = { pid: number; rows: WorkRow[] };

const toplevels = new Map<string, string>();
const toplevel = (cwd: string) => {
	const known = toplevels.get(cwd);
	if (known) return known;
	let top = path.resolve(cwd);
	try {
		top = execFileSync("git", ["rev-parse", "--show-toplevel"], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim() || top;
	} catch {}
	toplevels.set(cwd, top);
	return top;
};
export const repoDir = (cwd: string) => path.join(getAgentDir(), "work", createHash("sha1").update(toplevel(cwd)).digest("hex"));
export const fileOf = (cwd: string, sessionId: string) => path.join(repoDir(cwd), `${sessionId}.json`);

export function readFile(file: string): WorkFile {
	try {
		const parsed = JSON.parse(fs.readFileSync(file, "utf8")) as Partial<WorkFile>;
		return { pid: parsed.pid ?? 0, rows: Array.isArray(parsed.rows) ? parsed.rows : [] };
	} catch {
		return { pid: 0, rows: [] };
	}
}

export function writeFile(file: string, rows: WorkRow[], pid = process.pid, now = Date.now()): void {
	const kept = rows.filter((row) => row.status !== "done" || now - row.at < DONE_KEEP_MS);
	if (!kept.length) {
		fs.rmSync(file, { force: true });
		return;
	}
	fs.mkdirSync(path.dirname(file), { recursive: true });
	const temp = `${file}.${process.pid}.tmp`;
	fs.writeFileSync(temp, `${JSON.stringify({ pid, rows: kept }, null, 2)}\n`);
	fs.renameSync(temp, file);
}
