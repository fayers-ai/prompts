import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

/** One value of the installed `pi-context/forks.json`, or undefined when the file or key is missing. */
export function installedValue(key: string, agentDir = getAgentDir()): unknown {
	try {
		return JSON.parse(fs.readFileSync(path.join(agentDir, "pi-context", "forks.json"), "utf8"))[key];
	} catch {
		return undefined;
	}
}

/** Whether `cwd` is `dir` or inside it, with a leading `~` in `dir` expanded. */
export function inside(cwd: string, dir: string): boolean {
	return !path.relative(path.resolve(dir.replace(/^~(?=$|\/)/, os.homedir())), path.resolve(cwd)).startsWith("..");
}

/** Whether maintenance mode is on in `cwd`: `maintenance` of the installed `forks.json` is true, and `cwd` is its `maintenanceDir` or inside it when one is set. */
export function maintenanceOn(cwd: string, agentDir = getAgentDir()): boolean {
	const dir = installedValue("maintenanceDir", agentDir);
	return installedValue("maintenance", agentDir) === true && (typeof dir !== "string" || inside(cwd, dir));
}
