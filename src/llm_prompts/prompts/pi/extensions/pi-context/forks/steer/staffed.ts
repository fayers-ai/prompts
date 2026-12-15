// Defines the fork_cancel and fork_steer tools, and registers a tool that also takes a work ask key for a fork name.
import { defineTool, type ExtensionAPI, type ExtensionToolContext, type ToolDefinition } from "@earendil-works/pi-coding-agent";
import { type TSchema, Type } from "typebox";
import type { Background } from "../../background.ts";
import { type Registry, recordMainTools } from "../../registry.ts";
import { type Priority, PRIORITY_PARAM } from "../slots.ts";
import { TURNS_PARAM } from "../budget.ts";
import { assertMayFork } from "../session.ts";
import { assertNotPaused } from "../../pause/index.ts";
import { attachWork, staffedBy } from "./work-hint.ts";

/** Registers a tool whose `name` may be a work ask key that exactly one fork staffs: it acts on that fork and says so first in its result. */
export function registerStaffed<T extends TSchema, D>(pi: ExtensionAPI, registry: Registry, tool: ToolDefinition<T, D>) {
	pi.registerTool({ ...tool, async execute(callId, params, ...rest) {
		const named = params as { name: string };
		const staffed = staffedBy(registry.all(), named.name);
		const result = await tool.execute(callId, (staffed ? { ...params, name: staffed.fork } : params) as typeof params, ...rest);
		return staffed ? { ...result, content: [{ type: "text" as const, text: `${staffed.note}: ${result.content[0].type === "text" ? result.content[0].text : ""}` }, ...result.content.slice(1)] } : result;
	} });
}

type SteerFork = (ctx: ExtensionToolContext, name: string, message: string, callId: string, refs: boolean, turns?: number, priority?: Priority) => Promise<{ content: { type: "text"; text: string }[]; details: { name: string } }>;

/** The fork_cancel tool: drops a queued task, cancels a fork waiting for its stub, or stops a live fork. `dropWaiter` forgets the cold worker named `name` that waits for its stub. */
export const cancelTool = (registry: Registry, background: Background, dropWaiter: (name: string) => void) => defineTool({
	name: "fork_cancel",
	label: "Fork cancel",
	description: "Stop a live background fork by name, also a cold worker still waiting for its stub, or drop the task fork_resume queued for it first, also one a finished fork kept. A writer's worktree stays where it is, and fork_resume continues the fork.",
	promptSnippet: "Stop a live background fork",
	parameters: Type.Object({ name: Type.String({ description: "Name of the background fork" }) }),
	async execute(toolCallId, params, _signal, _onUpdate, ctx) {
		recordMainTools(ctx, toolCallId);
		assertMayFork();
		const queued = registry.all().reverse().find((run) => !run.stub && run.name === params.name && run.next !== undefined);
		if (queued) {
			const { next } = queued;
			registry.update(queued.id, { next: undefined, nextWork: undefined, nextTurns: undefined, nextPriority: undefined });
			return { content: [{ type: "text", text: `dropped the queued task of fork ${queued.name}: ${next}` }], details: { name: queued.name } };
		}
		if (background.cancelWaiting(params.name)) {
			dropWaiter(params.name);
			return { content: [{ type: "text", text: `cancelled fork ${params.name}: it was waiting for its stub and never starts` }], details: { name: params.name } };
		}
		const run = background.cancel(params.name);
		if (!run) throw new Error(`no live background fork ${params.name}`);
		return { content: [{ type: "text", text: [`cancelled fork ${run.name}${run.worktree ? ` (worktree ${run.worktree} kept)` : ""}`, run.dropped].filter(Boolean).join(" ") }], details: { name: run.name } };
	},
});

/** The fork_steer tool: steers a live fork or continues a finished one through `steerFork`. */
export const steerTool = (registry: Registry, steerFork: SteerFork) => defineTool({
	name: "fork_steer",
	label: "Fork steer",
	description: "Send a message to a live background fork. It reaches the fork after its current tool calls, before its next model call. A finished fork instead resumes in the background with the message as its new task, at priority when given. A fork whose last prompt ended before it replied queues the message as its next task.",
	promptSnippet: "Steer a live background fork, or resume a finished one",
	parameters: Type.Object({ name: Type.String({ description: "Name of the background fork" }), message: Type.String({ description: "What the fork should do differently or also do" }), work: Type.Optional(Type.String({ description: "The key of the work ask a running fork staffs from now on, for a fork started without one" })), turns: TURNS_PARAM, priority: PRIORITY_PARAM }),
	async execute(toolCallId, params, _signal, _onUpdate, ctx) {
		recordMainTools(ctx, toolCallId);
		assertNotPaused();
		assertMayFork(ctx, params.work); attachWork(registry, params.name, params.work);
		return steerFork(ctx, params.name, params.message, toolCallId, true, params.turns, params.priority);
	},
});
