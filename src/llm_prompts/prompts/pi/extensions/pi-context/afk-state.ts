// Records which pi sessions are AFK as files in `pi-context/afk` of the pi agent directory, and raises parallel-work limits while any is.
import fs from "node:fs";
import path from "node:path";

/** How many times its normal limit a parallel-work limit may reach while a session is AFK. */
export const AFK_LIMIT_FACTOR = 2;

const afkDir = (agentDir: string) => path.join(agentDir, "pi-context", "afk");

const alive = (pid: number) => {
	try {
		process.kill(pid, 0);
		return true;
	} catch (error) {
		return (error as NodeJS.ErrnoException).code === "EPERM";
	}
};

/** Writes the AFK state file of `sessionId` holding this process's id when `on`, else removes it. */
export function writeAfkState(agentDir: string, sessionId: string, on: boolean): void {
	const file = path.join(afkDir(agentDir), `${sessionId}.pid`);
	try {
		if (on) {
			fs.mkdirSync(afkDir(agentDir), { recursive: true });
			fs.writeFileSync(file, String(process.pid));
		} else fs.rmSync(file, { force: true });
	} catch {}
}

/** Whether a live process has an AFK state file. Shortcut: a file of a killed process is ignored but kept, upgrade when they pile up. */
export function afkActive(agentDir: string): boolean {
	try {
		return fs.readdirSync(afkDir(agentDir)).some((name) => alive(Number(fs.readFileSync(path.join(afkDir(agentDir), name), "utf8"))));
	} catch {
		return false;
	}
}
