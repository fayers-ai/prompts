// Tells the model once per change that the installed pi extensions changed on disk since the session loaded them, so it runs reload_now at a safe point. Adds one line to the next tool result, or a message at the next run start.
// Env: PI_CODING_AGENT_DIR (the agent directory whose extensions folder is watched), PI_CONTEXT_CHILD (a delegate, which is short-lived and gets no note)
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";

type File = { mtimeMs: number; hash: string };

/** The function's result, or undefined when it throws, as files may vanish while an install rewrites them. */
function attempt<T>(read: () => T): T | undefined {
	try {
		return read();
	} catch {
		return undefined;
	}
}

/** The file's sha256, or "" when it can't be read, which never matches a recorded hash. */
const hashOf = (file: string) => attempt(() => createHash("sha256").update(fs.readFileSync(file)).digest("hex")) ?? "";

/** File types pi loads as extension code or config, or reads for discovery, so a runtime file such as a log never counts as a change. */
const CODE_FILE = /\.(?:[cm]?[jt]sx?|json)$|^\.(?:git|fd)?ignore$/;

/** Every code file under dir except node_modules, by path relative to dir, following symlinks. A file that vanishes mid-scan is left out. */
function listFiles(dir: string): Map<string, number> {
	const files = new Map<string, number>();
	const seen = new Set<string>();
	const walk = (sub: string) => {
		const real = attempt(() => fs.realpathSync(path.join(dir, sub)));
		if (!real || seen.has(real)) return;
		seen.add(real);
		for (const name of attempt(() => fs.readdirSync(real)) ?? []) {
			const rel = path.join(sub, name);
			const stat = attempt(() => fs.statSync(path.join(dir, rel)));
			if (stat?.isDirectory() && name !== "node_modules") walk(rel);
			else if (stat?.isFile() && CODE_FILE.test(name)) files.set(rel, stat.mtimeMs);
		}
	};
	walk("");
	return files;
}

/** The files whose content differs from the snapshot, including added and removed ones. Updates the snapshot's mtimes for files whose content is unchanged. */
function changedFiles(dir: string, snapshot: Map<string, File>): string[] {
	const now = listFiles(dir);
	const changed = [...snapshot.keys()].filter((rel) => !now.has(rel));
	for (const [rel, mtimeMs] of now) {
		const known = snapshot.get(rel);
		if (known?.mtimeMs === mtimeMs) continue;
		if (known && known.hash === hashOf(path.join(dir, rel))) known.mtimeMs = mtimeMs;
		else changed.push(rel);
	}
	return changed.sort();
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_CONTEXT_CHILD) return;
	const dir = path.join(getAgentDir(), "extensions");
	const snapshot = new Map([...listFiles(dir)].map(([rel, mtimeMs]) => [rel, { mtimeMs, hash: hashOf(path.join(dir, rel)) }]));
	let noted = "";
	let pending: string | undefined;
	pi.on("turn_end", () => {
		const changed = changedFiles(dir, snapshot);
		const key = changed.join("\n");
		if (!changed.length || key === noted) return;
		noted = key;
		const names = changed.slice(0, 5).join(", ") + (changed.length > 5 ? `, and ${changed.length - 5} more` : "");
		pending = `[extensions] The installed pi extensions changed on disk since this session loaded them (${names}). This session still runs the old code. Only a session already running needs a reload, as a new session loads them. Run reload_now at a safe point. With a large context, rewind or compact_now first, as a reload breaks the prompt cache.`;
	});
	pi.on("before_agent_start", () => {
		if (!pending) return;
		const content = pending;
		pending = undefined;
		return { message: { customType: "stale-extensions", content, display: false } };
	});
	pi.on("tool_result", (event) => {
		if (event.parentToolCallId || !pending) return;
		const text = pending;
		pending = undefined;
		return { content: [...event.content, { type: "text" as const, text }], structuredContent: event.structuredContent };
	});
}
