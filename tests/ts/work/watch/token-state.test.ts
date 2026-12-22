import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { readStates } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/links.ts";
import { asAuthRejected, AuthRejected, setRejected, tokenRejected, useTokenNote } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/token.ts";

const rejection = (ref: string) => ({ stderr: `watch: GitHub token rejected: HTTP 401 Bad credentials for ${ref}.\n` });

describe("rejected token state", () => {
	const bin = tempDir("token-state-bin");
	const line = JSON.stringify({ source: "gh-pr acme/widgets#5", condition: "timeout", fields: { state: "OPEN", merged: "false", conflicts: "false", ci: "pending", comments: "" } });
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\ncase "$*" in *"#5"*) echo '${line}';; esac\ncase "$*" in *"#6"*) echo "watch: GitHub request failed for acme/widgets#6 (HTTP 404)." >&2; exit 1;; esac\nexit 124\n`, { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	test("a batch where one ref 401s keeps the warning and changes no link state", async () => {
		setRejected("HTTP 401 Bad credentials");
		const links = [{ ref: "acme/widgets#5", kind: "pr" }, { ref: "acme/widgets#6", kind: "pr" }];
		fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho "watch: GitHub token rejected: HTTP 401 Bad credentials for acme/widgets#6." >&2\nexit 1\n`, { mode: 0o755 });
		await assert.rejects(readStates(links), AuthRejected);
		assert.equal(tokenRejected(), "HTTP 401 Bad credentials for acme/widgets#6.");
		assert.equal(asAuthRejected(rejection("acme/widgets#6"))?.reason, "HTTP 401 Bad credentials for acme/widgets#6.");
	});

	test("the lead wakes once per outage, whatever ref the error names", () => {
		const sent: string[] = [];
		const shown: boolean[] = [];
		const changes: number[] = [];
		const tell = useTokenNote({ sendMessage: (message: { content: string; display: boolean }) => void (sent.push(message.content), shown.push(message.display)) } as never, "work-links", () => void changes.push(1));
		setRejected("HTTP 401 for #5");
		tell({} as never);
		setRejected("HTTP 401 for #6");
		tell({} as never);
		assert.equal(sent.length, 1);
		assert.deepEqual(shown, [true]);
		assert.equal(changes.length, 1);
	});
});

describe("batch watch that GitHub rejects", () => {
	const bin = tempDir("token-final-bin");
	const calls = path.join(bin, "calls.log");
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho "$*" >> ${calls}\necho "watch: GitHub token rejected: HTTP 401 Bad credentials." >&2\nexit 1\n`, { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	test("an auth failure rejects the whole batch after one call, with no per-ref read", async () => {
		await assert.rejects(readStates([{ ref: "acme/widgets#5", kind: "pr" }, { ref: "acme/widgets#6", kind: "pr" }]), AuthRejected);
		assert.equal(fs.readFileSync(calls, "utf8").trim().split("\n").length, 1);
	});
});

describe("watch that times out with no output", () => {
	const bin = tempDir("token-empty-bin");
	fs.writeFileSync(path.join(bin, "fai-prompts"), "#!/bin/sh\nexit 124\n", { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	test("exit 124 with empty stdout keeps the token warning", async () => {
		setRejected("HTTP 401 Bad credentials");
		await readStates([{ ref: "acme/widgets#5", kind: "pr" }]);
		assert.equal(tokenRejected(), "HTTP 401 Bad credentials");
	});
});
