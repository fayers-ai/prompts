import { Type } from "typebox";
import { installedAgents } from "./agent.ts";
import { TURNS_PARAM } from "./budget.ts";
import { PRIORITY_PARAM } from "./slots.ts";

export const forkParamsOf = () => Type.Object({
	task: Type.String({ description: "What the delegate should find out or check" }),
	role: Type.Optional(Type.Union([Type.Literal("reader"), Type.Literal("writer"), Type.Literal("team")], { description: "reader (default) reads only, writer commits in its own worktree, or in place in a linked worktree given as target, team forks readers and writers as its members, can own one change through push and PR to merge, and reports once" })),
	name: Type.Optional(Type.String({ pattern: "^[a-z0-9-]{1,24}$", description: "Short name for the delegate" })),
	target: Type.Optional(Type.String({ description: "Path of another directory, git checkout or worktree to read or land in, instead of this session's" })),
	base: Type.Optional(Type.String({ description: "Writer or team only, with a new branch: the ref it starts from, such as origin/main, or the branch name itself to continue a kept local branch from its tip. Default: the current branch" })),
	branch: Type.Optional(Type.String({ description: "Writer or team only: a branch for its worktree to start on, which it pushes instead of landing on the current branch. A branch already on origin, such as an open PR's, starts from its origin tip, without base" })),
	from: Type.Optional(Type.String({ pattern: "^[a-z0-9-]{1,24}$", description: "Name of a finished fork: run on a new copy of its session, at its model and effort, instead of on this session" })),
	model: Type.Optional(Type.String({ pattern: "^[A-Za-z0-9][\\w./:@-]*$", description: "Run as a cold worker on this model: provider/id (optionally :thinking) or a tier name such as sol or opus. Any model starts an empty session with no context and no prompt cache from you, so the task must be self-contained" })),
	agent: Type.Optional(Type.String({ pattern: "^[a-z][\\w-]*(@[\\w.-]+(:[\\w-]+)?)?$", description: `Run as a cold worker of this agent type: <role>, <role>@<alias> or <role>@<alias>:<effort>, such as worker or reasoner@opus:xhigh. It picks the model and, unless role is set, the role. A missing alias or effort is the first installed one.${installedAgents()} Not with model, from or mode` })),
	reason: Type.Optional(Type.String({ description: "Writer or team on a judgment tier (a reasoner or reviewer agent, or an opus model) only: a short reason this work needs judgment, not worker@sonnet or worker@haiku" })),
	mode: Type.Optional(Type.Literal("cold", { description: "cold, without model or from: start cold on your model with a summary of this session instead of a copy" })),
	work: Type.Optional(Type.String({ description: "The key of the work ask this fork staffs, so the work tool counts the ask as staffed while the fork is live. The key must come from an earlier work add or a listed open ask" })), turns: TURNS_PARAM, priority: PRIORITY_PARAM,
});
