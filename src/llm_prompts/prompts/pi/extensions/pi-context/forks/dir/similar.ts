// Names the directories beside a missing fork target, for the error that says the target does not exist.
import fs from "node:fs";
import path from "node:path";

/** ". Did you mean <dirs>?" for the directories beside a missing `dir` whose names contain its name, else "". */
export function similarDirs(dir: string): string {
	const parent = path.dirname(dir), name = path.basename(dir);
	let near: string[] = [];
	try {
		near = fs.readdirSync(parent, { withFileTypes: true }).filter((entry) => entry.isDirectory() && entry.name.includes(name)).map((entry) => path.join(parent, entry.name));
	} catch {}
	return near.length ? `. Did you mean ${near.sort().join(" or ")}?` : "";
}
