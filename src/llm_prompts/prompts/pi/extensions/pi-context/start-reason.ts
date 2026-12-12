// Names how a pi session started, so lost forks resume at once after a reload or a restart and wait for the first user message after a manual start.
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { tempRoot } from "./tmp/scratch.ts";

const restartMarker = (file: string) => path.join(tempRoot(process.env), `pi-restart-${createHash("sha256").update(file).digest("hex").slice(0, 16)}.marker`);
const MARKER_MAX_AGE_MS = 5 * 60_000;
let seenStart: { file: string; reason: string; at: number } | undefined;

/** Notes that pi restarts itself on session file `file`, so the next start of that file resumes lost runs at once. */
export function markRestart(file: string | undefined) {
	if (!file) return;
	seenStart = undefined;
	fs.writeFileSync(restartMarker(file), "");
}

/** Names a session start: "reload" and "restart" resume lost runs at once, "held" is a manual start or resume that waits for the user's first message, and any other reason stays as given. Both session_start handlers get the same answer. */
export function startReason(reason: string, file: string | undefined): string {
	if (reason === "reload") return reason;
	if (reason !== "startup" && reason !== "resume") return reason;
	if (seenStart && seenStart.file === (file ?? "") && Date.now() - seenStart.at < 10_000) return seenStart.reason;
	let restarted = false;
	if (file) {
		const marker = restartMarker(file);
		try {
			restarted = Date.now() - fs.statSync(marker).mtimeMs < MARKER_MAX_AGE_MS;
			fs.rmSync(marker);
		} catch {}
	}
	seenStart = { file: file ?? "", reason: restarted ? "restart" : "held", at: Date.now() };
	return seenStart.reason;
}

