import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { loadExtension, tempDir, useEnv } from "./helpers.ts";

const failed = (toolName: string, text: string) => ({ toolName, isError: true, content: [{ type: "text", text }] });

const bash = (command: string, text: string) => ({ ...failed("bash", text), input: { command } });

async function load(maintenance: boolean, settings = {}) {
	const agentDir = tempDir("failure-agent");
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maintenance }));
	const ext = await loadExtension("failure-watch", { agentDir, pi: { getSettings: () => settings } });
	return { ext, note: async () => (await ext.fire("before_agent_start", { prompt: "hi" }, ext.ctx))?.message?.content as string | undefined };
}

describe("failure-watch", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("says nothing when maintenance mode is off", async () => {
		const { ext, note } = await load(false);
		await ext.fire("tool_result", failed("codemode", "Script failed: boom"));
		assert.equal(await note(), undefined);
	});

	test("flags each failure and tells the lead to investigate a new class once", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("fork", "unknown model tier opus: use provider/id or one of "));
		await ext.fire("tool_result", failed("fork", "unknown model tier haiku: use provider/id or one of "));
		const first = await note();
		assert.match(first!, /NEW fork: unknown model tier _: use provider\/id or one of \(x2\)/);
		assert.match(first!, /MUST start an investigation fork/);
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", failed("fork", "unknown model tier sonnet: use provider/id or one of "));
		const again = await note();
		assert.match(again!, /fork: unknown model tier _.*\(x1\)/);
		assert.doesNotMatch(again!, /NEW|MUST start/);
	});

	test("ignores a bash call whose only failure is a trailing grep or test finding nothing", async () => {
		const { ext, note } = await load(true);
		for (const command of ["echo 'a;b && c' 2>&1 | rg foo", "test -f a", "[ -d a ]"]) {
			await ext.fire("tool_result", bash(command, "Command exited with code 1"));
		}
		await ext.fire("tool_result", bash("ls | grep -c x", "0\n\nCommand exited with code 1"));
		assert.equal(await note(), undefined);
	});

	test("counts a no-match exit 1 that printed an error, or ran under a pipefail shell prefix", async () => {
		const plain = await load(true);
		await plain.ext.fire("tool_result", bash("grep x f > /dev/null/out", "bash: /dev/null/out: Not a directory\n\nCommand exited with code 1"));
		assert.match((await plain.note())!, /bash\[grep\] exit 1 \(x1\)/);
		const pipefail = await load(true, { shellCommandPrefix: "set -o pipefail" });
		await pipefail.ext.fire("tool_result", bash("false | grep x", "Command exited with code 1"));
		assert.match((await pipefail.note())!, /bash\[false\] exit 1 \(x1\)/);
	});

	test("counts exit 1 where an earlier command could have failed before the grep", async () => {
		const { ext, note } = await load(true);
		for (const command of ["false && grep x a", "set -o pipefail; false | grep x", "cd a || grep x b"]) {
			await ext.fire("tool_result", bash(command, "Command exited with code 1"));
		}
		const text = await note();
		assert.match(text!, /bash\[false\] exit 1 \(x1\)/);
		assert.match(text!, /bash\[set\] exit 1 \(x1\)/);
		assert.match(text!, /bash\[cd\] exit 1 \(x1\)/);
	});

	test("labels a bash failure by its command and exit code", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("cd repo && just test", "\u001b[1mbuild\u001b[0m\nCommand exited with code 2"));
		await ext.fire("tool_result", bash("ls | grep x", "grep: bad\n\nCommand exited with code 2"));
		const text = await note();
		assert.match(text!, /NEW bash\[just\] exit 2 \(x1\)/);
		assert.match(text!, /NEW bash\[ls\] exit 2 \(x1\)/);
		await ext.fire("tool_result", bash("cd 'dir with spaces' && just", "Command exited with code 3"));
		assert.match((await note())!, /NEW bash\[just\] exit 3 \(x1\)/);
	});

	test("labels a failed codemode script by its error line", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("codemode", "Script failed\nWall time 0.3 seconds\n\nScript error: TypeError: cannot read property 'x' of undefined"));
		assert.match((await note())!, /NEW codemode: TypeError: cannot read property _ of undefined \(x1\)/);
	});

	test("reads a codemode error from a later text block, with or without an enriched header", async () => {
		const { ext, note } = await load(true);
		const output = { type: "text", text: "partial\n\nScript error:\nRangeError: too deep\n    at <anonymous>" };
		for (const header of ["Script failed", "Script failed: RangeError: too deep"]) {
			const content = [{ type: "text", text: `${header}\nWall time 0.1 seconds\nOutput:\n` }, output];
			await ext.fire("tool_result", { toolName: "codemode", isError: true, content });
		}
		assert.match((await note())!, /NEW codemode: RangeError: too deep \(x2\)/);
	});

	test("ignores a successful result and a delegate", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", { toolName: "codemode", isError: false, content: [{ type: "text", text: "ok" }] });
		assert.equal(await note(), undefined);
	});

	describe("retrospective due", () => {
		const done = { toolName: "work", isError: false, input: { action: "done" }, content: [] };
		const readSkill = { toolName: "read", isError: false, input: { path: "/x/skills/retrospective/SKILL.md" }, content: [] };

		test("is due after a compaction or work done until the skill is read", async () => {
			for (const event of ["session_compact", "work"]) {
				const { ext, note } = await load(true);
				await (event === "work" ? ext.fire("tool_result", done) : ext.fire("session_compact", {}, ext.ctx));
				assert.match((await note())!, /retrospective due: run the retrospective skill/);
				assert.match((await note())!, /retrospective due/);
				await ext.fire("tool_result", readSkill);
				assert.equal(await note(), undefined);
			}
		});

		test("is silent when maintenance is off", async () => {
			const { ext, note } = await load(false);
			await ext.fire("session_compact", {}, ext.ctx);
			await ext.fire("tool_result", done);
			assert.equal(await note(), undefined);
		});
	});
});
