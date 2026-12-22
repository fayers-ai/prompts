import { runner } from "../proc/runner.ts";

export type FoundPr = { repo: string; number: number; url: string; title: string; updatedAt?: string };
export type FoundIssue = FoundPr & { createdAt: string; score: number };
const TIMEOUT_MS = 60_000;

/** The user's open PRs and the open issues, best Priority score first, in the own repos, from `fai-prompts issue discover --json`. PRs in the merge queue and issues an open PR closes are left out. A failed read gives none. */
export async function discover(signal?: AbortSignal): Promise<{ prs: FoundPr[]; issues: FoundIssue[] }> {
	try {
		const { stdout } = await runner.execFile("fai-prompts", ["issue", "discover", "--json"], { timeout: TIMEOUT_MS, maxBuffer: 1 << 20, signal });
		const parsed = JSON.parse(stdout) as { prs?: FoundPr[]; issues?: FoundIssue[] };
		return { prs: Array.isArray(parsed.prs) ? parsed.prs : [], issues: Array.isArray(parsed.issues) ? parsed.issues : [] };
	} catch {
		return { prs: [], issues: [] };
	}
}
