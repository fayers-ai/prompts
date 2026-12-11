import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { commit, newRepo, subjects } from "../../merge-helpers.ts";
import { load } from "./fork-stub.ts";

test("a team's writers land in the team's worktree, and the team lands and reports once its members finish", async () => {
	const repo = newRepo();
	const { spawned, appended, sent, fork, finish } = await load(repo);
	await fork({ name: "crew", task: "Fix it all.", role: "team" });
	const team = spawned[0].cwd;
	assert.match(spawned[0].prompt, /^You are the team coordinator.*\n\nFix it all\.$/s);
	await fork({ name: "fix", task: "Fix it.", role: "writer", agentId: "agent1" });
	await fork({ name: "look", task: "Read it.", agentId: "agent1" });
	assert.equal(path.dirname(spawned[1].cwd), `${team}-worktrees`);
	assert.equal(spawned[2].cwd, team);
	await finish("agent1", "Waiting.");
	commit(spawned[1].cwd, "fix.txt", "fixed", "fix the thing");
	await finish("agent2", "Fixed it.");
	await finish("agent3", "It says hello.");
	assert.deepEqual(subjects(team, "-1"), ["fix the thing"]);
	assert.deepEqual(sent.map(({ to }) => to.agentId), ["agent1", "agent1"]);
	assert.match(sent[0].text, /^fork fix landed .*\n\nFixed it\.$/s);
	assert.equal(sent[1].text, "fork look done: It says hello.");
	assert.deepEqual(appended, []);
	await finish("agent1", "All fixed.");
	assert.deepEqual(subjects(repo, "-1"), ["fix the thing"]);
	assert.match(appended[0], /^fork crew landed .*\n\nAll fixed\.$/s);
});

test("a team that aborts while its members run stops them and reports to the lead", async () => {
	const { appended, called, fork, abort, finish } = await load(newRepo());
	await fork({ name: "crew", task: "Fix it all.", role: "team" });
	await fork({ name: "fix", task: "Fix it.", role: "writer", agentId: "agent1" });
	await fork({ name: "look", task: "Read it.", agentId: "agent1" });
	await abort("agent1");
	assert.deepEqual(called, [{ tool: "TaskStop", task_id: "agent2" }, { tool: "TaskStop", task_id: "agent3" }]);
	assert.match(appended[0], /^fork crew escalated: .*\n\nstopped fix, look$/s);
	await finish("agent2", "Late.");
	assert.equal(appended.length, 1);
});

test("only the main session and a team may fork, a team may not fork a team, and fork_list shows the caller's own forks", async () => {
	const { fork, list } = await load(newRepo());
	await fork({ name: "fix", task: "Fix it.", role: "writer" });
	assert.match((await fork({ name: "sub", task: "Help.", agentId: "agent1" })).deny, /role writer may not use mcp__fai__fork/);
	await fork({ name: "crew", task: "Fix it all.", role: "team" });
	assert.match((await fork({ name: "sub", task: "Lead.", role: "team", agentId: "agent2" })).deny, /a team may not fork a team/);
	await fork({ name: "fix", task: "Fix it.", role: "writer", agentId: "agent2" });
	assert.match((await fork({ name: "sub", task: "Help.", agentId: "agent3" })).deny, /role writer may not use/);
	assert.match((await list("agent2")).result, /^fix \[writer\] running \u00b7 .*crew-worktrees\/fix-2 \(fork\/fix-2\)$/);
	assert.match((await list()).result, /^fix \[writer\] running .*\ncrew \[team\] running /);
});
