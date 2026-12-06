import assert from "node:assert/strict";
import { test } from "node:test";
import { ROLES, decide } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

test("a writer may not run git stash except list and show", () => {
	for (const command of ["git stash", "git stash pop", "cd /wt && git -C /wt stash push -m x", "git status; git stash drop", "FOO=1 git stash", "A=1 B='x y' git stash pop", "env GIT_PAGER=cat git stash", "env -i git stash", "echo 'a;b' && git stash"]) {
		assert.match(decide(ROLES.writer, "bash", { command }, "/wt", "/repo")?.reason ?? "", /git stash.*WIP commit.*git diff > file/, command);
	}
	for (const command of ["git stash list", "git stash show -p", "git status", "git log --grep stash", "git commit -m 'wip; git stash'", "echo \"x && git stash pop\"", "git commit -m \"a|git stash\""]) assert.equal(decide(ROLES.writer, "bash", { command }, "/wt", "/repo"), undefined, command);
});
