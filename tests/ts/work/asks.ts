import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

/** Writes open asks into the work file of session `sessionId` for a non-git `cwd`, as the work tool stores them. */
export function addAsks(agentDir: string, cwd: string, keys: string[], sessionId = "main-id", type?: string): string {
	const file = path.join(agentDir, "work", createHash("sha1").update(path.resolve(cwd)).digest("hex"), `${sessionId}.json`);
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, JSON.stringify({ pid: process.pid, rows: keys.map((key) => ({ key, text: key, status: "doing", at: Date.now(), ...(type && { type }) })) }));
	return cwd;
}
