// Names the work in a worktree that has not landed: its uncommitted files and unpushed commit subjects.
import { CONTEXT_FILES, PUSH_REMOTE, type Ran } from "../../core/landing.js";

type Git = (cwd: string, ...args: string[]) => Promise<Ran>;
const LIMIT = 5;

/** A sentence naming each uncommitted file and up to `LIMIT` unpushed commit subjects of the worktree at `path`, or "" when git shows none. `up` is the upstream ref. */
export async function describeUnlanded(git: Git, path: string, up: string): Promise<string> {
	const lines = async (...args: string[]) => {
		const ran = await git(path, ...args);
		return ran.code === 0 ? ran.out.split("\n").filter(Boolean) : [];
	};
	const files = (await lines("status", "--porcelain")).filter((line) => !CONTEXT_FILES.test(line)).map((line) => line.slice(3));
	const commits = await lines("log", "--oneline", "HEAD", "--not", up, `--remotes=${PUSH_REMOTE}`);
	const parts = [
		files.length && `uncommitted: ${files.slice(0, LIMIT).join(", ")}${files.length > LIMIT ? `, and ${files.length - LIMIT} more` : ""}`,
		commits.length && `unpushed: ${commits.slice(0, LIMIT).join("; ")}${commits.length > LIMIT ? `; and ${commits.length - LIMIT} more` : ""}`,
	].filter(Boolean);
	return parts.length ? ` (${parts.join(". ")})` : "";
}
