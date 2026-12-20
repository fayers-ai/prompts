// Saves a run whole once and then only its changed fields, and merges those records back into the runs on restore.
import fs from "node:fs";
import path from "node:path";
import { isOwnRun, type Run } from "./registry.ts";

/** The custom entry type a session saves its runs under. */
export const RUN_TYPE = "pi-context-run";

/** A saved record: a whole run, or with `delta` only the fields that changed since the record before it. */
type Saved = Partial<Run> & { id: string; delta?: true };

const fieldsOf = (run: Run): Record<string, string> => Object.fromEntries(Object.entries(run).map(([key, value]) => [key, JSON.stringify(value)]));

export class RunSaves {
	private saved = new Map<string, Record<string, string>>();

	/** Appends the run whole the first time and only its changed fields after, a cleared field as null, and nothing where none changed. */
	save(run: Run, append: (data: Saved) => void) {
		const current = fieldsOf(run);
		const previous = this.saved.get(run.id);
		const changed = [...new Set([...Object.keys(current), ...Object.keys(previous ?? {})])].filter((key) => current[key] !== previous?.[key]);
		if (previous && !changed.length) return;
		append(previous ? { id: run.id, delta: true, ...Object.fromEntries(changed.map((key) => [key, run[key as keyof Run] ?? null])) } : { ...run });
		this.saved.set(run.id, current);
	}

	/** Forgets every saved run, then takes `runs` as saved, so their next saves hold only changed fields. */
	reset(runs: Iterable<Run> = []) {
		this.saved = new Map([...runs].map((run) => [run.id, fieldsOf(run)]));
	}
}

/** The latest state of each own run. A whole record replaces the one before it. A delta record, or an unmarked record without a name, merges into it. */
export function savedRuns(entries: readonly { type: string; customType?: string; data?: unknown }[], type: string, saves: RunSaves, own = isOwnRun): Map<string, Run> {
	const latest = new Map<string, Run>();
	for (const entry of entries) {
		if (entry.type !== "custom" || entry.customType !== type) continue;
		const { delta, ...data } = entry.data as Saved;
		const base = delta || !("name" in data) ? latest.get(data.id) : undefined;
		const merged = { ...base, ...Object.fromEntries(Object.entries(data).map(([key, value]) => [key, value ?? undefined])) } as Run;
		if (own(merged)) latest.set(data.id, merged);
	}
	saves.reset(latest.values());
	return latest;
}

/** The latest state of each own run as saved in session file `file` now, such as by another pi process on the session, skipping a line still being written. */
export function savedRunsIn(file: string): Map<string, Run> {
	let lines: string[] = [];
	try {
		lines = fs.readFileSync(file, "utf8").split("\n");
	} catch {}
	const entries = lines.flatMap((line) => {
		try {
			return [JSON.parse(line)];
		} catch {
			return [];
		}
	});
	return savedRuns(entries, RUN_TYPE, new RunSaves());
}

/** How long ago another session file of the same directory last changed for `savedRunsBefore` to read its runs. */
export const EARLIER_SESSION_MS = 24 * 60 * 60 * 1000;

/** The saved runs of the other session files in the directory of `file` that changed within a day, such as the session before a live handoff, newest session last. */
export function savedRunsBefore(file: string): Run[] {
	const dir = path.dirname(file);
	let names: string[] = [];
	try {
		names = fs.readdirSync(dir).filter((name) => name.endsWith(".jsonl"));
	} catch {}
	return names
		.map((name) => path.join(dir, name))
		.filter((other) => other !== file)
		.flatMap((other) => {
			try {
				const { mtimeMs } = fs.statSync(other);
				return Date.now() - mtimeMs <= EARLIER_SESSION_MS ? [{ other, mtimeMs }] : [];
			} catch {
				return [];
			}
		})
		.sort((a, b) => a.mtimeMs - b.mtimeMs)
		.flatMap(({ other }) => [...savedRunsIn(other).values()]);
}

type Entry = Parameters<typeof savedRuns>[0][number];
const cachedEntries = new Map<string, { stamp: string; entries: Entry[] }>();

/** The run records in session file `file`, parsed again only when its device, inode, size, modified time or changed time moved. A file that fails to stat or read gives none and is tried again on the next call. Each file asked for is added to `asked`. The cache holds a file until `pruneRunEntries` drops it. */
export function cachedRunEntries(file: string, asked?: Set<string>): Entry[] {
	asked?.add(file);
	try {
		const stat = fs.statSync(file);
		const stamp = [stat.dev, stat.ino, stat.size, stat.mtimeMs, stat.ctimeMs].join(":");
		if (cachedEntries.get(file)?.stamp !== stamp) cachedEntries.set(file, { stamp, entries: fs.readFileSync(file, "utf8").split("\n").filter((line) => line.includes(RUN_TYPE)).map((line) => JSON.parse(line)) });
		return cachedEntries.get(file)?.entries ?? [];
	} catch {
		cachedEntries.delete(file);
		return [];
	}
}

/** Drops the cached run records of every session file not in `keep`, so the cache holds only the files the latest sample asked for. */
export function pruneRunEntries(keep: Iterable<string>): void {
	const kept = new Set(keep);
	for (const file of cachedEntries.keys()) if (!kept.has(file)) cachedEntries.delete(file);
}
