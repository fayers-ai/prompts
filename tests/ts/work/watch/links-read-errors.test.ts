import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { load } from "../helpers.ts";

describe("work link read failures", () => {
	const bin = tempDir("work-read-errors-bin");
	const lines = path.join(bin, "lines.jsonl");
	const failure = path.join(bin, "failure");
	const args = path.join(bin, "args.log");
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho "$@" >> ${args}\ncase "$*" in *--interval*) for i in $(seq 300); do [ -f ${failure} ] && { cat ${failure} >&2; exit 1; }; sleep 0.1; done; exit 0;; esac\n[ -f ${failure} ] && { cat ${failure} >&2; exit 1; }\ncat ${lines}\nexit 124\n`, { mode: 0o755 });
	fs.writeFileSync(path.join(bin, "gh"), "#!/bin/sh\necho ok\n", { mode: 0o755 });
	useEnv(() => ({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_STREAM_RETRY_MS: "50", PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	/** Waits on a PR that read once, makes every later read fail with `message`, and returns the work note after `reads` more reads. Four reads pass the three-miss limit, and the restart backoff stays under a second. */
	async function noteAfterFailures(message: string, reads: number) {
		fs.rmSync(failure, { force: true });
		fs.writeFileSync(lines, `${JSON.stringify({ source: "gh-pr acme/widgets#5", condition: "timeout", fields: { state: "OPEN", merged: "false", conflicts: "false", ci: "pending", comments: "" } })}\n`);
		const { ext, ctx, work } = await load(2, tempDir("work-agent"), { sendMessage: () => {} });
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		fs.writeFileSync(failure, message);
		const reading = () => fs.readFileSync(args, "utf8").split("\n").filter((line) => line.includes("--interval")).length;
		const start = reading();
		const deadline = Date.now() + 15_000;
		while (reading() < start + reads && Date.now() < deadline) {
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await new Promise((resolve) => setTimeout(resolve, 50));
		}
		assert.ok(reading() >= start + reads, "the watch did not restart");
		return ext.module.workNote(ctx) as string;
	}

	test("reads that fail with a rate limit or a network error leave the ask unflagged", async () => {
		assert.doesNotMatch(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5 (HTTP 403).\n", 4), /stale|could not be read/);
		assert.doesNotMatch(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5.\n", 4), /stale|could not be read/);
	});

	test("three reads that find the PR missing flag the ask as unreadable", async () => {
		assert.match(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5 (HTTP 404).\n", 4), /acme\/widgets#5 could not be read 3 times in a row/);
	});
});
