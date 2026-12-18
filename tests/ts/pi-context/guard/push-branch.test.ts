import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { tempDir } from "../../helpers.ts";
import { ROLES, decide } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

function worktree(branch: string): string {
	const dir = tempDir("push-branch-");
	execFileSync("git", ["init", "-q", "-b", branch, dir]);
	return fs.realpathSync(dir);
}

const push = (dir: string, command: string) => decide(ROLES.writer, "bash", { command }, dir);

describe("a writer's git push destination", () => {
	test("is blocked when it names another branch, with the remedy", () => {
		const dir = worktree("fork/w-x");
		for (const command of ["git push origin HEAD:w-x", "git push origin fork/w-x:w-x", "git push -u origin w-x", "git push origin +HEAD:refs/heads/other", "cd /a && git -C . push --force-with-lease origin HEAD:other"]) {
			assert.match(push(dir, command)?.reason ?? "", /push to the current branch fork\/w-x/, command);
		}
	});

	test("is allowed on the current branch", () => {
		const dir = worktree("fork/w-x");
		for (const command of ["git push", "git push origin", "git push origin HEAD", "git push -u origin fork/w-x", "git push origin HEAD:fork/w-x", "git push origin HEAD:refs/heads/fork/w-x", "git push --force-with-lease origin fork/w-x", "git push origin --tags", "echo git push origin HEAD:x"]) {
			assert.equal(push(dir, command), undefined, command);
		}
	});

	test("ignores shell redirects", () => {
		const dir = worktree("fork/w-x");
		for (const command of ["git push origin HEAD 2>&1", "git push origin HEAD > log", "git push origin HEAD 2>/dev/null", "git push origin HEAD >> out.log 2>&1"]) {
			assert.equal(push(dir, command), undefined, command);
		}
		assert.match(push(dir, "git push origin HEAD:other 2>&1")?.reason ?? "", /push to the current branch[^]*fork_resume\(\{name, task, branch: "other"\}\)/);
	});

	test("is not checked without a branch to compare", () => {
		const dir = worktree("fork/w-x");
		execFileSync("git", ["-C", dir, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "--allow-empty", "-m", "x"]);
		execFileSync("git", ["-C", dir, "checkout", "-q", "--detach"]);
		assert.equal(push(dir, "git push origin HEAD:other"), undefined);
		assert.equal(push(path.join(dir, "missing"), "git push origin HEAD:other"), undefined);
	});
});
