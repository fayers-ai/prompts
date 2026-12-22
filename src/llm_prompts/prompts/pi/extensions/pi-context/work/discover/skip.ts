import fs from "node:fs";
import path from "node:path";
import { repoDir } from "../store.ts";

const fileOf = (cwd: string) => path.join(repoDir(cwd), "discover-skip.json");

/** The refs (`owner/repo#N`) of discovered asks dropped in this repo, each with the ISO time of the drop. */
export function readSkip(cwd: string): Record<string, string> {
	try {
		return JSON.parse(fs.readFileSync(fileOf(cwd), "utf8")) as Record<string, string>;
	} catch {
		return {};
	}
}

/** Records that the discovered ask for `ref` was dropped at `now`. */
export function dropSkip(cwd: string, ref: string, now = Date.now()): void {
	fs.mkdirSync(repoDir(cwd), { recursive: true });
	fs.writeFileSync(fileOf(cwd), JSON.stringify({ ...readSkip(cwd), [ref]: new Date(now).toISOString() }));
}

/** Whether `ref` was dropped at or after its last update, so discovery leaves it out. */
export const dropped = (skip: Record<string, string>, ref: string, updatedAt?: string): boolean => ref in skip && !(updatedAt && Date.parse(updatedAt) > Date.parse(skip[ref]));

/** The ref a discovered row was found by, read from its key (`pr-<repo>-<n>` or `issue-<repo>-<n>`), whatever the order of its links. */
export function discoveredRef(row: { key: string; links?: { ref: string }[] }): string {
	const [, name, num] = /^(?:pr|issue)-(.+)-(\d+)$/.exec(row.key) ?? [];
	return row.links?.find((link) => name && link.ref.toLowerCase().endsWith(`/${name}#${num}`.toLowerCase()))?.ref ?? "";
}
