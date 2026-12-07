import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { ROLES, decide } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

const block = (command: string) => decide(ROLES.writer, "bash", { command }, "/wt", "/repo", "/agent")?.reason ?? "";

describe("writer guard on bash writes", () => {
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
		]) assert.match(block(command), /may write only inside \/wt/, command);
		for (const command of [
			"echo x > f",
			"echo x > /wt/sub/f 2>&1",
			"just > /tmp/just.log 2>&1",
			"echo x >&2",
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
