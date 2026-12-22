import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { loadExtension, tempDir, useEnv } from "./helpers.ts";

const failed = (toolName: string, text: string) => ({ toolName, isError: true, content: [{ type: "text", text }] });

const bash = (command: string, text: string) => ({ ...failed("bash", text), input: { command } });

const ok = (toolName: string, input: object) => ({ toolName, isError: false, input, content: [] });

async function load(maintenance: boolean, settings = {}, { maintenanceDir, cwd, retroCount = "5" }: { maintenanceDir?: string; cwd?: string; retroCount?: string } = {}) {
	const agentDir = tempDir("failure-agent");
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maintenance, maintenanceDir }));
	const ext = await loadExtension("failure-watch", { agentDir, pi: { getSettings: () => settings, exec: async () => ({ code: 0, stdout: `${retroCount}\n`, stderr: "", killed: false }) }, ctx: cwd ? { cwd } : {} });
	return { ext, note: async () => (await ext.fire("before_agent_start", { prompt: "hi" }, ext.ctx))?.message?.content as string | undefined };
}

describe("failure-watch", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("says nothing when maintenance mode is off", async () => {
		const { ext, note } = await load(false);
		await ext.fire("tool_result", failed("codemode", "Script failed: boom"));
		assert.equal(await note(), undefined);
	});

	test("runs only in a session inside the maintenance dir when one is set", async () => {
		for (const [cwd, on] of [["/work/other", false], ["/work/maint-other", false], ["/work/maint", true], ["/work/maint/sub", true]] as const) {
			const { ext, note } = await load(true, {}, { maintenanceDir: "/work/maint", cwd });
			await ext.fire("tool_result", failed("codemode", "Script failed: boom"));
			const shown = await note();
			assert.equal(Boolean(shown?.includes("NEW codemode")), on, cwd);
			if (!on) assert.equal(shown, undefined, cwd);
			const result = await ext.fire("tool_result", { toolName: "work", isError: false, input: { action: "done" }, content: [{ type: "text", text: "done x." }] });
			assert.equal(Boolean(result?.content.at(-1).text.includes("retrospective due")), on, cwd);
		}
	});

	test("flags each failure and tells the lead to investigate a new class once", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("fork", "unknown model tier opus: use provider/id or one of "));
		await ext.fire("tool_result", failed("fork", "unknown model tier haiku: use provider/id or one of "));
		const first = await note();
		assert.match(first!, /NEW fork: unknown model tier haiku: use provider\/id or one of \(x2\)/);
		assert.match(first!, /MUST start an agent to investigate/);
		await ext.fire("tool_result", ok("fork", { task: "t" }));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", failed("fork", "unknown model tier sonnet: use provider/id or one of "));
		const again = await note();
		assert.match(again!, /fork: unknown model tier sonnet.*\(x1\)/);
		assert.doesNotMatch(again!, /NEW|MUST start/);
	});

	test("ignores a bash call whose only failure is a trailing grep or test finding nothing", async () => {
		const { ext, note } = await load(true);
		for (const command of ["echo 'a;b && c' 2>&1 | rg foo", "test -f a", "[ -d a ]", "cd repo && rg -n foo src", "git grep -n foo", "git -C repo grep foo -- src", "cd x && git log -3 | head; rg -n foo file", "ls a\nrg foo", "pgrep -f server", "diff a b", "cmp a b"]) {
			await ext.fire("tool_result", bash(command, "(no output)\n\nCommand exited with code 1"));
		}
		for (const command of ["ls | grep -c x", "git worktree remove a && git worktree list | grep -c resolve", "ls a; ls b | grep -c x"]) {
			await ext.fire("tool_result", bash(command, "0\n\nCommand exited with code 1"));
		}
		assert.equal(await note(), undefined);
	});

	test("ignores a lone diff or cmp that exits 1 and prints the differences", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("diff a b", "1c1\n< a\n---\n> b\n\nCommand exited with code 1"));
		await ext.fire("tool_result", bash("cd x && cmp a b", "a b differ: byte 1, line 1\n\nCommand exited with code 1"));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", bash("diff a b || true", "1c1\n< a\n---\n> b\n\nCommand exited with code 1"));
		assert.match((await note()) ?? "", /bash\[diff\] exit 1/);
	});

	test("names a chained bash call by the command that set the exit and skips a trailing grep that found nothing", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash('ls ~/skills/; grep -n "scope" ~/config.toml', "a\nb\n\nCommand exited with code 1"));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", bash("ls a; ls b", "ls: cannot access 'b'\n\nCommand exited with code 1"));
		assert.match((await note()) ?? "", /bash\[ls\] exit 1/);
	});

	test("ignores pipes inside a command substitution when naming the failed command", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("rg -n foo $(grep -l x a | head -3)", "Command exited with code 1"));
		await ext.fire("tool_result", bash("grep -c x `ls | head -1`", "0\n\nCommand exited with code 1"));
		assert.equal(await note(), undefined);
	});

	test("names a loop by the command in its body and skips a trailing grep -v that found nothing", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("cd ~/git/x; for p in $(pgrep -x git); do readlink /proc/$p/cwd; done", "Command exited with code 1"));
		assert.match((await note()) ?? "", /bash\[readlink\] exit 1/);
		await ext.fire("tool_result", bash("cd ~/git/x; test -e X && stat X; fuser X; pgrep -fa git | grep -v pgrep", "a\n\nCommand exited with code 1"));
		assert.doesNotMatch((await note()) ?? "", /grep|cd\]/);
	});

	test("ignores a guard refusal that asks to repeat the call anyway", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("reload_now", "background forks a, b are still running. A reload ends them. Call reload_now again to reload anyway."));
		await ext.fire("tool_result", failed("checkpoint", 'rewind to "user" costs more than it saves. Keep working, or pass force: true to rewind anyway.'));
		await ext.fire("tool_result", failed("checkpoint", 'rewind to "user" costs more than it saves: it writes ~7K tokens to the cache again (~$0.04), and folding ~5K tokens saves ~$0.02 over the next 10 requests. Keep working, or pass force: true to rewind anyway.'));
		await ext.fire("tool_result", failed("checkpoint", 'rewind to "user" costs more than it saves: it writes ~7K tokens to the cache again (~$0.04). Keep working, or resend the same rewind with the same summary and force: true to apply it. The summary is still usable.'));
		await ext.fire("tool_result", failed("codemode", "Script error: MUST use the llm-prompts/contribute.md skill part before running this command."));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", failed("reload_now", "boom"));
		assert.match((await note())!, /reload_now: boom/);
	});

	test("ignores a guard block or refusal that names a command or skill to run", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("codemode", "Error: MUST NOT use `gh` to ready a PR in acme/widgets. MUST run `fai-prompts contribute ready 12`."));
		await ext.fire("tool_result", bash("fai-prompts contribute ready 12", "not marked ready (blocked by MUST run the pr-review skill on the diff)\n\nCommand exited with code 1"));
		await ext.fire("tool_result", failed("codemode", "Error: blocked. MUST use the `git-usage/tidy.md` skill part"));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", failed("codemode", "Error: MUST NOT write outside the worktree"));
		assert.match((await note())!, /outside the worktree/);
	});

	test("ignores the memory recall block", async () => {
		const { ext, note } = await load(true);
		const block = "RECALLED MEMORY: this call matches a recall trigger. Check the call against these observations, then run it again if it still holds. The repeat call runs:\n- obs";
		await ext.fire("tool_result", failed("codemode", "Error: " + block));
		await ext.fire("tool_result", failed("codemode", "Script error: " + block));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", failed("codemode", "Error: MUST NOT write outside the worktree"));
		assert.match((await note())!, /outside the worktree/);
	});

	test("ignores the refine-plan score gate exiting 1 on pass false", async () => {
		const { ext, note } = await load(true);
		const out = '{"pass": false, "gate_message": "BLOCKED: quality=9.0"}\n\nCommand exited with code 1';
		await ext.fire("tool_result", bash("uv run python ~/.pi/agent/skills/refine-plan/score.py '{\"quality\": []}'", out));
		await ext.fire("tool_result", bash("python3 score.py < in.json", out));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", bash("python3 score.py bad", "Traceback (most recent call last):\nValueError\n\nCommand exited with code 1"));
		assert.match((await note())!, /bash\[python3\] exit 1/);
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
			await ext.fire("tool_result", bash(command, "(no output)\n\nCommand exited with code 1"));
		}
		const text = await note();
		assert.match(text!, /bash\[false\] exit 1 \(x2\)/);
		assert.match(text!, /bash\[cd\] exit 1 \(x1\)/);
		for (const command of ["grep -c x f && false", "git a || git b | grep -c x"]) await ext.fire("tool_result", bash(command, "3\n\nCommand exited with code 1"));
		const counted = await note();
		assert.match(counted!, /bash\[grep\] exit 1 \(x1\)/);
		assert.match(counted!, /bash\[git\] exit 1 \(x1\)/);
	});

	test("labels a bash failure by its command and exit code", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("cd repo && just test", "\u001b[1mbuild\u001b[0m\nCommand exited with code 2"));
		await ext.fire("tool_result", bash("ls | grep x", "grep: bad\n\nCommand exited with code 2"));
		const text = await note();
		assert.match(text!, /NEW bash\[just\] exit 2 \(x1\)/);
		assert.match(text!, /NEW bash\[grep\] exit 2 \(x1\)/);
		await ext.fire("tool_result", bash("cd 'dir with spaces' && just", "Command exited with code 3"));
		assert.match((await note())!, /NEW bash\[just\] exit 3 \(x1\)/);
	});

	test("labels a command list by its last command and reads the exit code before a trailing note", async () => {
		const { ext, note } = await load(true);
		const trailing = "\n\nCommand exited with code 1\nFailed tool call `execute_command`: a. If your own mistake caused it, fix it.";
		await ext.fire("tool_result", bash("cd dir && ls; just x", `a\nb${trailing}`));
		assert.match((await note())!, /NEW bash\[just\] exit 1 \(x1\)/);
	});

	test("ignores a no-match exit 1 followed by a trailing note", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("rg x dir", "(no output)\n\nCommand exited with code 1\nFailed tool call `execute_command`: (no output)."));
		assert.equal(await note(), undefined);
	});

	test("ignores a git query whose exit 1 is its answer", async () => {
		const { ext, note } = await load(true);
		for (const command of ["git diff --quiet", "git merge-base --is-ancestor a b", "git -C d rev-parse --verify refs/x", "git grep foo", "git -P grep foo", "git --no-pager diff --quiet", "egrep -r x dir", "fgrep x f", "git -P -C d grep x"])
			await ext.fire("tool_result", bash(command, "(no output)\n\nCommand exited with code 1"));
		assert.equal(await note(), undefined);
	});

	test("labels a failed codemode script by its error line", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("codemode", "Script failed\nWall time 0.3 seconds\n\nScript error: TypeError: cannot read property 'x' of undefined"));
		assert.match((await note())!, /NEW codemode: TypeError: cannot read property 'x' of undefined \(x1\)/);
	});

	test("shows the raw error line with its quoted and backtick names", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("checkpoint", 'Unknown target "fork:own-x". Use `user`, `turn` or "fork:own-y".'));
		assert.match((await note())!, /NEW checkpoint: Unknown target "fork:own-x"\. Use `user`, `turn` or "fork:own-y"\. \(x1\)/);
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

	test("marks a failure no later call of its turn acted on, and tells the lead to act on it", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("gh api graphql -f query=x", "bad field\n\nCommand exited with code 1"));
		await ext.fire("tool_result", { toolName: "read", isError: false, input: { path: "a" }, content: [] });
		const text = await note();
		assert.match(text!, /bash\[gh\] exit 1 \(x1\), not acted on/);
		assert.match(text!, /MUST act on each failure marked not acted on/);
	});

	test("a fork task quoting a failure's raw line covers its class", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("checkpoint", 'Unknown target "fork:x" after 3 marks'));
		await ext.fire("tool_result", ok("fork", { task: 'Fix checkpoint: Unknown target "fork:x" after 3 marks' }));
		assert.match((await note())!, /checkpoint: Unknown target "fork:x" after 3 marks \(x1\), covered/);
	});

	test("keeps digits in the tool name and caps the line, not the prefix", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", failed("mcp__s3__get", `E 42 ${"x".repeat(130)}`));
		assert.match((await note())!, new RegExp(`NEW mcp__s3__get: E 42 ${"x".repeat(115)} \\(x1\\)`));
	});

	test("a fork that owns a failure covers its class, so a later failure of it needs no action", async () => {
		const { ext, note } = await load(true);
		const ready = (state: string) => bash("fai-prompts contribute ready --tier agent 1599", `#1599: not marked ready (CI is ${state})\n\nCommand exited with code 1`);
		await ext.fire("tool_result", ready("pending"));
		await ext.fire("tool_result", ok("fork_steer", { name: "ready-wait", message: "also handle bash[fai-prompts] exit 1" }));
		const first = await note();
		assert.match(first!, /bash\[fai-prompts\] exit 1 \(x1\), covered/);
		assert.doesNotMatch(first!, /NEW|MUST/);
		await ext.fire("tool_result", ready("fail"));
		const later = await note();
		assert.match(later!, /bash\[fai-prompts\] exit 1 \(x1\), covered/);
		assert.doesNotMatch(later!, /MUST/);
	});

	test("a memory write acts on a lead's own mistake but leaves its class uncovered", async () => {
		const { ext, note } = await load(true);
		const graphql = bash("gh api graphql -f query=x", "Field 'commit' doesn't exist on type 'PullRequestCommitConnection'\n\nCommand exited with code 1");
		await ext.fire("tool_result", graphql);
		await ext.fire("tool_result", ok("mcp__memory__add_observations", {}));
		assert.doesNotMatch((await note())!, /, not acted on|, covered|MUST act/);
		await ext.fire("tool_result", graphql);
		assert.match((await note())!, /bash\[gh\] exit 1 \(x1\), not acted on/);
	});

	test("counts a failure as acted on after a retry of the same call, a memory write, or an owning work add, link or start or fork that names its class", async () => {
		const klass = "bash[gh] exit 1";
		const actions = [
			ok("bash", { command: "cd repo && gh api graphql -f query=x | jq ." }),
			ok("mcp__memory__add_observations", {}),
			ok("mcp__memory__vote", {}),
			ok("work", { action: "add", key: "k", title: klass }),
			ok("work", { action: "link", key: "k", ref: klass }),
			ok("work", { action: "start", key: "k", note: klass }),
			ok("fork", { task: `investigate ${klass}` }),
		];
		for (const action of actions) {
			const { ext, note } = await load(true);
			await ext.fire("tool_result", bash("gh api graphql -f query=x", "bad field\n\nCommand exited with code 1"));
			await ext.fire("tool_result", action);
			assert.doesNotMatch((await note())!, /not acted on/, action.toolName);
		}
	});

	test("an owning call covers only the class it names, and a codemode script's source is not a call", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("gh api x", "bad\n\nCommand exited with code 1"));
		await ext.fire("tool_result", bash("just", "bad\n\nCommand exited with code 2"));
		await ext.fire("tool_result", ok("fork", { task: "investigate bash[just] exit 2" }));
		await ext.fire("tool_result", ok("codemode", { code: 'await tools.fork({task: "bash[gh] exit 1"})' }));
		const text = await note();
		assert.match(text!, /bash\[gh\] exit 1 \(x1\), not acted on/);
		assert.match(text!, /bash\[just\] exit 2 \(x1\), covered/);
	});

	test("a retry must repeat the same command or target path", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("gh api graphql -f query=x", "bad\n\nCommand exited with code 1"));
		await ext.fire("tool_result", { ...failed("read", "ENOENT"), input: { path: "a" } });
		await ext.fire("tool_result", ok("bash", { command: "gh api repos/x" }));
		await ext.fire("tool_result", ok("read", { path: "b" }));
		const text = await note();
		assert.match(text!, /bash\[gh\] exit 1 \(x1\), not acted on/);
		assert.match(text!, /read: ENOENT \(x1\), not acted on/);
	});

	test("skips a failure whose identical retry succeeded, and keeps its class new for a later failure", async () => {
		const { ext, note } = await load(true);
		const search = { toolName: "mcp__docs__search", input: { query: "a" } };
		const script = { toolName: "codemode", input: { code: "await tools.x()" } };
		for (const call of [search, script]) await ext.fire("tool_result", { ...failed(call.toolName, "MCP error -32001: Request timed out"), input: call.input });
		await ext.fire("tool_result", ok(search.toolName, { query: "a" }));
		await ext.fire("tool_result", ok(script.toolName, { code: "await tools.x()" }));
		assert.equal(await note(), undefined);
		await ext.fire("tool_result", { ...failed(search.toolName, "MCP error -32001: Request timed out"), input: search.input });
		await ext.fire("tool_result", ok(search.toolName, { query: "b" }));
		assert.match((await note())!, /NEW mcp__docs__search: MCP error -32001: Request timed out \(x1\)/);
	});

	test("skips a codemode failure whose failed nested call a later script repeated with success", async () => {
		const { ext, note } = await load(true);
		const write = { name: "mcp__memory__create_entities", args: '{"project":"other"}' };
		const guard = "WRONG SCOPE: run the exact same call again to proceed.";
		const script = (code: string, calls: object[], isError: boolean) => ({ toolName: "codemode", isError, input: { code }, content: [{ type: "text", text: `Script failed: Error: ${guard}` }], details: { calls } });
		await ext.fire("tool_result", script("a", [{ name: "work", args: "{}", status: "ok" }, { ...write, status: "error", error: guard }], true));
		await ext.fire("tool_result", script("b", [{ ...write, args: '{"project":"x"}', status: "ok" }], false));
		assert.match((await note())!, /NEW codemode: Error: WRONG SCOPE/);
		await ext.fire("tool_result", script("a", [{ ...write, status: "error", error: guard }], true));
		await ext.fire("tool_result", script("b", [{ name: "work", args: "{}", status: "ok" }, { ...write, status: "ok" }], false));
		assert.equal(await note(), undefined);
	});

	test("drops only the retried input of a class, and counts a noted class afresh", async () => {
		const { ext, note } = await load(true);
		const timeout = (query: string) => ({ ...failed("mcp__docs__search", "MCP error -32001: Request timed out"), input: { query } });
		await ext.fire("tool_result", timeout("a"));
		await ext.fire("tool_result", timeout("b"));
		await ext.fire("tool_result", ok("mcp__docs__search", { query: "a" }));
		assert.match((await note())!, /search: MCP error -32001: Request timed out \(x1\)/);
		await ext.fire("tool_result", timeout("c"));
		assert.match((await note())!, /search: MCP error -32001: Request timed out \(x1\), not acted on/);
		await ext.fire("tool_result", timeout("d"));
		await ext.fire("tool_result", ok("mcp__docs__search", { query: "d" }));
		assert.equal(await note(), undefined);
	});

	test("drops every repeat of the retried input from the count", async () => {
		const { ext, note } = await load(true);
		const timeout = (query: string) => ({ ...failed("mcp__docs__search", "MCP error -32001: Request timed out"), input: { query } });
		await ext.fire("tool_result", timeout("a"));
		await ext.fire("tool_result", timeout("a"));
		await ext.fire("tool_result", timeout("b"));
		await ext.fire("tool_result", ok("mcp__docs__search", { query: "a" }));
		assert.match((await note())!, /search: MCP error -32001: Request timed out \(x1\)/);
	});

	test("keeps a failure the lead has not acted on for the next note, where an owner can cover it", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", bash("gh api x", "bad\n\nCommand exited with code 1"));
		assert.match((await note())!, /NEW bash\[gh\] exit 1 \(x1\), not acted on/);
		const kept = await note();
		assert.match(kept!, /bash\[gh\] exit 1 \(x1\), not acted on/);
		assert.doesNotMatch(kept!, /NEW/);
		await ext.fire("tool_result", ok("fork", { task: "bash[gh] exit 1" }));
		assert.match((await note())!, /bash\[gh\] exit 1 \(x1\), covered/);
		assert.equal(await note(), undefined);
	});

	test("ignores a successful result and a delegate", async () => {
		const { ext, note } = await load(true);
		await ext.fire("tool_result", { toolName: "codemode", isError: false, content: [{ type: "text", text: "ok" }] });
		assert.equal(await note(), undefined);
	});

	describe("retrospective due", () => {
		const done = { toolName: "work", isError: false, input: { action: "done" }, content: [{ type: "text", text: "done x." }] };
		const read = (file: string, isError = false) => ({ toolName: "read", isError, input: { path: file }, content: [] });
		const skill = () => path.join(process.env.PI_CODING_AGENT_DIR!, "skills", "retrospective", "SKILL.md");
		const prompt = (text: string) => ({ message: { role: "user", content: [{ type: "text", text }] } });
		const settle = async (ext: Awaited<ReturnType<typeof load>>["ext"]) =>
			(await ext.fire("agent_before_settle", { entries: [] }, ext.ctx)) as { entries: { content: string }[]; continue: boolean } | undefined;

		test("is due after a compaction until the skill is read or loaded", async () => {
			const loads: (() => [string, object, string?])[] = [
				() => ["tool_result", read(skill())],
				() => ["tool_result", read("@skills/retrospective/SKILL.md"), process.env.PI_CODING_AGENT_DIR],
				() => ["message_end", prompt(`<skill name="retrospective" location="${skill()}">\nbody\n</skill>\n\nnow`)],
			];
			for (const loaded of loads) {
				const { ext } = await load(true);
				await ext.fire("session_compact", {}, ext.ctx);
				const [name, payload, cwd] = loaded();
				await ext.fire(name, payload, cwd ? { ...ext.ctx, cwd } : ext.ctx);
				assert.equal(await settle(ext), undefined);
			}
		});

		test("clears once a retrospective resets its counter", async () => {
			const { ext } = await load(true);
			await ext.fire("session_compact", {}, ext.ctx);
			await ext.fire("tool_result", { ...ok("bash", { command: "cline-hook retro-count --reset" }) });
			assert.equal(await settle(ext), undefined);
		});

		test("never repeats at an agent start", async () => {
			const { ext, note } = await load(true);
			await ext.fire("session_compact", {}, ext.ctx);
			await ext.fire("tool_result", done);
			assert.equal(await note(), undefined);
		});

		test("shows on the work done result itself", async () => {
			const { ext } = await load(true);
			const result = await ext.fire("tool_result", done);
			assert.match(result.content.at(-1).text, /retrospective due: you MUST run the retrospective skill/);
		});

		test("shows once at settle after a compaction in the same run", async () => {
			const { ext } = await load(true);
			assert.equal(await settle(ext), undefined);
			await ext.fire("session_compact", {}, ext.ctx);
			const first = await settle(ext);
			assert.match(first!.entries[0].content, /retrospective due/);
			assert.equal(first!.continue, true);
			assert.equal(await settle(ext), undefined);
		});

		test("stays due after a failed read, a read of another file with the same suffix, or a skill command that did not load", async () => {
			const { ext } = await load(true);
			await ext.fire("session_compact", {}, ext.ctx);
			await ext.fire("tool_result", read(skill(), true));
			await ext.fire("tool_result", read("/elsewhere/skills/retrospective/SKILL.md"));
			await ext.fire("input", { text: "/skill:retrospective" }, ext.ctx);
			await ext.fire("message_end", prompt("/skill:retrospective"), ext.ctx);
			assert.match((await settle(ext))!.entries[0].content, /retrospective due/);
		});

		test("stays hidden while fewer than five sessions ran since the last retrospective", async () => {
			const { ext } = await load(true, {}, { retroCount: "4" });
			const result = await ext.fire("tool_result", done);
			assert.equal(result, undefined);
			await ext.fire("session_compact", {}, ext.ctx);
			assert.equal(await settle(ext), undefined);
		});

		test("is silent when maintenance is off", async () => {
			const { ext, note } = await load(false);
			await ext.fire("session_compact", {}, ext.ctx);
			await ext.fire("tool_result", done);
			assert.equal(await note(), undefined);
		});
	});
});
