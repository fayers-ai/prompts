import fs from "node:fs";
import { runner } from "./runner.ts";
import { asAuthRejected, clearRejected, setRejected } from "./token.ts";

const GH_TIMEOUT_MS = 30_000;
const GH_RETRY_MS = 1_000;
const GH_ATTEMPTS = 3;
/** The error patterns `llm_prompts.git.network` also retries, kept in one file so both sides classify a failure alike. */
const shared = JSON.parse(fs.readFileSync(new URL("./transient-errors.json", import.meta.url), "utf8")) as { rateLimit: string; gateway: string };
const TRANSIENT = new RegExp(`${shared.rateLimit}|${shared.gateway}`, "i");

const text = (error: unknown) => ["stderr", "stdout"].map((stream) => String((error as Record<string, unknown>)?.[stream] ?? "").trim()).filter(Boolean).join("\n");

/** The first line `gh` gave for a failed call, cut for an error message, else "". */
export const ghReason = (error: unknown) => text(error).split("\n")[0].slice(0, 200);

/** Whether a failed `gh api` call is worth a retry, as a secondary rate limit or a gateway error is. */
const isTransient = (error: unknown) => TRANSIENT.test(text(error));

/** The `html_url` of issue or PR `number` of `slug`, read through `gh api` run in `cwd`. Retries a transient error with a growing wait, then throws the last error. Throws `AuthRejected`, with no retry, where GitHub rejected the token. */
export async function readUrl(slug: string, number: string, cwd: string): Promise<string> {
	const wait = Number(process.env.PI_CONTEXT_GH_RETRY_MS) || GH_RETRY_MS;
	for (let attempt = 1; ; attempt++) {
		try {
			const { stdout } = await runner.execFile("gh", ["api", `repos/${slug}/issues/${number}`, "--jq", ".html_url"], { cwd, timeout: GH_TIMEOUT_MS });
			clearRejected();
			return stdout.trim();
		} catch (error) {
			const auth = asAuthRejected(error);
			if (auth) {
				setRejected(auth.reason);
				throw auth;
			}
			if (attempt >= GH_ATTEMPTS || !isTransient(error)) throw error;
			await new Promise((resolve) => setTimeout(resolve, wait * 2 ** (attempt - 1)));
		}
	}
}
