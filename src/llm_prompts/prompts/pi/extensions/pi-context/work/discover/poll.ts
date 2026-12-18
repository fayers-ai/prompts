import { runner } from "../proc/runner.ts";

export type FoundPr = { repo: string; number: number; url: string; title: string };
const TIMEOUT_MS = 60_000;

/** The user's open PRs in the own repos that are not in the merge queue, from `fai-prompts issue discover --json`. A failed read gives none. */
export async function discoverPrs(signal?: AbortSignal): Promise<FoundPr[]> {
	try {
		const { stdout } = await runner.execFile("fai-prompts", ["issue", "discover", "--json"], { timeout: TIMEOUT_MS, maxBuffer: 1 << 20, signal });
		const parsed = JSON.parse(stdout) as { prs?: FoundPr[] };
		return Array.isArray(parsed.prs) ? parsed.prs : [];
	} catch {
		return [];
	}
}
