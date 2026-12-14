import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { useEnv } from "../../helpers.ts";
import { ROLES, decide } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

useEnv({ PI_CONTEXT_STATE_DIR: undefined });

const block = (toolName: string, input: Record<string, unknown>) => decide(ROLES.writer, toolName, input, "/wt", "/repo", "/agent")?.reason ?? "";

describe("writer guard on installed prompt files", () => {
	test("write and edit under the agent dir name the source to edit", () => {
		for (const toolName of ["write", "edit"]) assert.match(block(toolName, { path: "/agent/rules/x.md" }), /installed prompt.*\/agent.*\/wt\/src\/llm_prompts\/prompts\//);
	});

	test("bash redirects into the agent dir are blocked, reads are not", () => {
		for (const command of ["echo x > /agent/rules/x.md", "echo x >>/agent/x", "cat a | tee /agent/x", "cat a | tee -a /agent/x", "echo x > '/agent/rules/x.md'", 'echo x > "/agent/x"', "cat a | tee '/agent/x'"]) assert.match(block("bash", { command }), /installed prompt/, command);
		for (const command of ["cat /agent/rules/x.md", "ls /agent", "echo x > /wt/x"]) assert.equal(block("bash", { command }), "", command);
	});

	test("bash redirects into a worktree under the agent dir are allowed", () => {
		const worktree = "/agent/pi-context/worktrees/wt";
		for (const command of [`echo x > ${worktree}/file`, `cat a | tee ${worktree}/log`]) assert.equal(decide(ROLES.writer, "bash", { command }, worktree, "/repo", "/agent"), undefined, command);
		assert.match(decide(ROLES.writer, "bash", { command: "echo x > /agent/rules/x.md" }, worktree, "/repo", "/agent")?.reason ?? "", /installed prompt/);
	});
});

describe("writer guard on other worktrees under the agent dir", () => {
	test("a file in a sibling worktree is not an installed prompt file", () => {
		const sibling = "/agent/pi-context/worktrees/core-1a2b3c4d/fix/.github/workflows/ci.yml";
		for (const toolName of ["write", "edit"]) assert.equal(block(toolName, { path: sibling }), "", toolName);
		assert.equal(block("bash", { command: `echo x > ${sibling}` }), "");
		assert.match(block("write", { path: "/agent/pi-context/other/x" }), /installed prompt/);
	});
});
