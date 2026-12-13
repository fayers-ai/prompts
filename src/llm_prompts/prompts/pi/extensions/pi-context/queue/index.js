// The maintenance queue: maintenance findings of sessions outside maintenanceDir, kept in the agent dir until a maintaining session resolves them.
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

/** @typedef {{ id: string, cwd: string, kind: string, quote: string }} QueuedFinding */

/** @param {string} agentDir */
const queueFile = (agentDir) => path.join(agentDir, "pi-context", "maintenance-queue.jsonl");

/**
 * Appends finding lines (`- <kind>: "<quote>"`) of a session in `cwd` to the queue.
 * @param {string} agentDir
 * @param {string} cwd
 * @param {string[]} lines
 */
export const queueFindings = (agentDir, cwd, lines) => {
	const entries = lines.flatMap((line) => {
		const match = /^- ([^:]+): (".*")$/.exec(line);
		return match ? [JSON.stringify({ id: randomUUID().slice(0, 8), cwd, kind: match[1], quote: JSON.parse(match[2]) })] : [];
	});
	if (!entries.length) return;
	fs.mkdirSync(path.dirname(queueFile(agentDir)), { recursive: true });
	fs.appendFileSync(queueFile(agentDir), entries.map((entry) => `${entry}\n`).join(""));
};

/**
 * The open findings in the queue, oldest first, skipping a line that does not parse.
 * @param {string} agentDir
 * @returns {QueuedFinding[]}
 */
export const queuedFindings = (agentDir) => {
	const file = queueFile(agentDir);
	if (!fs.existsSync(file)) return [];
	return fs.readFileSync(file, "utf8").split("\n").flatMap((line) => {
		try {
			return line ? [JSON.parse(line)] : [];
		} catch {
			return [];
		}
	});
};

/**
 * Removes the findings with these ids from the queue and returns how many it removed.
 * @param {string} agentDir
 * @param {string[]} ids
 */
export const resolveQueued = (agentDir, ids) => {
	const open = queuedFindings(agentDir), kept = open.filter(({ id }) => !ids.includes(id));
	if (kept.length < open.length) fs.writeFileSync(queueFile(agentDir), kept.map((entry) => `${JSON.stringify(entry)}\n`).join(""));
	return open.length - kept.length;
};

/**
 * The queue's findings grouped by kind, each with its id, quote and session directory.
 * @param {QueuedFinding[]} findings
 * @param {Record<string, string>} [acts] act line per kind label, listed under its kind
 */
export const queueListing = (findings, acts = {}) => {
	/** @type {Map<string, QueuedFinding[]>} */
	const byKind = new Map();
	for (const each of findings) byKind.set(each.kind, [...(byKind.get(each.kind) ?? []), each]);
	return findings.length
		? [...byKind].map(([kind, each]) => [`${kind} (${each.length}):`, ...each.map(({ id, quote, cwd }) => `- ${id}: ${JSON.stringify(quote)} (in ${cwd})`), ...(acts[kind] ? [acts[kind]] : [])].join("\n")).join("\n\n")
		: "No open maintenance findings.";
};
