import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { ROLES, decide } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

const block = (command: string) => decide(ROLES.writer, "bash", { command }, "/wt", "/repo", "/agent")?.reason ?? "";

describe("writer guard on bash writes", () => {
	test("worktree add, clone, git -C writes, mkdir, touch and sed -i outside the worktree are blocked with the new-fork next step", () => {
		for (const command of [
			"git worktree add /other/wt -b feat",
			"git -C /other worktree add ../x/wt",
			"git clone https://example.com/r.git /other/r",
			"git -C /other commit -m x",
			"git -C /other add -A",
			"mkdir -p /other/d",
			"touch /other/f",
			"sed -i s/a/b/ /other/f",
			"sed -i.bak -e s/a/b/ /other/f",
			"cd /other && git worktree add wt",
		]) assert.match(block(command), /new writer fork with that repo as target: reply blocked/, command);
		for (const command of ["git worktree add wt", "git clone https://example.com/r.git", "git -C sub commit -m x", "git -C /other status", "git -C /other log", "mkdir -p d", "touch /tmp/f", "sed -i s/a/b/ f", "sed s/a/b/ /other/f", "git worktree list"])
			assert.equal(block(command), "", command);
	});

	test("bash writes outside the worktree are blocked, writes inside it, to temp and to /dev are not", () => {
		for (const command of [
			"echo x > /other/f",
			"echo x >> ../f",
			"make 2> /other/log",
			"cat a | tee -a /other/f",
			"cp a b /other/",
			"mv -f a /other/b",
			"cp -t /other a b",
			"cd /other && echo x > f",
			"cd .. && cp a b",
			"echo x > ~/f",
			"cat > /other/f <<'EOF'\nhi\nEOF",
			"echo $(date) > /other/f",
			"(cd sub && make) > /other/log",
			"cd /other && (cd /wt) && echo x > f",
			"{ echo x; } > /other/f",
			"FOO=1 cp a /other/",
			"cmd >& /other/out.txt",
			"cmd &> /other/out.txt",
		]) assert.match(block(command), /may write only inside \/wt/, command);
		for (const command of [
			"echo x > f",
			"echo x > /wt/sub/f 2>&1",
			"just > /tmp/just.log 2>&1",
			"echo x >&2",
			"cmd > /dev/null 2>&1",
			"cmd 2>&1",
			"cmd >& /dev/null",
			"cmd > /dev/null",
			"cp a b",
			"mv a sub/",
			"cat > f <<'EOF'\nx > /other/f\nEOF",
			"echo 'a > /other/f'",
			"cd sub && cp a b",
			"git commit -m 'x'",
			"(cd /tmp && echo x > f)",
			"x=$(cd /other && pwd) && echo x > f",
			"diff <(sort a) b > out",
			"FOO=1 cp a b",
		]) assert.equal(block(command), "", command);
	});

	test("a bash write into installed prompt files gets the installed reason, inside a substitution too", () => {
		for (const command of ["echo x > /agent/f", "echo $(date) > /agent/f", "(cat a) | tee /agent/f"]) assert.match(block(command), /may not change installed prompt files under \/agent/, command);
	});
});

describe("writer guard on package manager caches", () => {
	test("bash may write the pnpm store and the uv cache, but not their siblings", () => {
		const env = { ...process.env };
		Object.assign(process.env, { PNPM_HOME: "/cache/pnpm", UV_CACHE_DIR: "/cache/uv" });
		try {
			assert.equal(block("echo x > /cache/pnpm/store/v11/f"), "");
			assert.equal(block("echo x > /cache/uv/f"), "");
			assert.match(block("echo x > /cache/other/f"), /may write only inside/);
		} finally {
			process.env = env;
		}
	});
});
