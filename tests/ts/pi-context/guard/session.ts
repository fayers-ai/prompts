import { loadExtension } from "../../helpers.ts";
import { BYTES_PER_TOKEN } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/tokens.ts";

type Options = { agentDir?: string; cwd?: string; hasUI?: boolean; activeTools?: string[]; entries?: any[] };
let id = 0;
const text = (tokens: number) => [{ type: "text", text: "x".repeat(tokens * BYTES_PER_TOKEN) }];

/** Loads pi-context on a fake branch that lands each call as pi does: tool_call, tool_result, tool_execution_end, then the result entry with message_end. */
export async function guardSession(settings: object = { llmPrompts: { inlineGuard: { tokens: 1000 } } }, options: Options = {}) {
	const entries: any[] = options.entries ?? [{ id: "u0", type: "message", message: { role: "user", content: "go" } }];
	/** Projected messages that replace an entry's own, as a checkpoint fold's context edits do. */
	const edits = new Map<string, object[]>();
	const sessionManager = {
		getSessionId: () => "s",
		getBranch: () => entries,
		getEntries: () => entries,
		getLeafId: () => entries.at(-1)?.id ?? null,
		buildSessionProjection: () => ({ entries: entries.map((e) => ({ sourceEntry: e, messages: edits.get(e.id) ?? (e.message ? [e.message] : []) })) }),
	};
	const ctx = { cwd: options.cwd ?? "/repo", sessionManager, ...(options.hasUI === false && { hasUI: false }) };
	const ext = await loadExtension("pi-context/index", { ...(options.agentDir && { agentDir: options.agentDir }), pi: { getSettings: () => settings, activeTools: options.activeTools ?? ["fork"] }, ctx: ctx as any });
	const call = (toolName: string, toolCallId: string, input: Record<string, unknown>, parentToolCallId?: string) =>
		ext.fire("tool_call", { toolName, toolCallId, input, ...(parentToolCallId && { parentToolCallId }) }) as Promise<{ block?: boolean; reason?: string } | undefined>;
	const land = async (toolName: string, toolCallId: string, input: Record<string, unknown>, content: object[], isError: boolean, extra: object = {}) => {
		await ext.fire("tool_result", { toolName, toolCallId, input, content, isError, ...extra });
		await ext.fire("tool_execution_end", { toolName, toolCallId, result: { content }, isError });
		const message = { role: "toolResult", toolCallId, toolName, content, isError, ...extra };
		entries.push({ id: `r${toolCallId}`, type: "message", message });
		await ext.fire("message_end", { message });
	};
	/** Runs one top-level call whose result has `tokens` tokens, unless the guard blocks it, and returns the block. */
	const attempt = async (toolName: string, input: Record<string, unknown> = {}, tokens = 0, extra: object = {}) => {
		const toolCallId = `t${id++}`;
		entries.push({ id: `a${toolCallId}`, type: "message", message: { role: "assistant", content: [{ type: "toolCall", id: toolCallId, name: toolName, arguments: input }] } });
		const block = await call(toolName, toolCallId, input);
		await land(toolName, toolCallId, input, block?.block ? [{ type: "text", text: block.reason }] : text(tokens), Boolean(block?.block), extra);
		return block;
	};
	const run = async (toolName: string, input: Record<string, unknown> = {}, tokens = 0, extra: object = {}) => Boolean((await attempt(toolName, input, tokens, extra))?.block);
	/** Runs a codemode script whose calls have `[toolName, input, tokens]`, adds each block reason to `reasons`, and returns which of them the guard blocked. */
	const script = async (calls: [string, Record<string, unknown>, number][], reasons: string[] = []) => {
		const toolCallId = `cm${id++}`;
		entries.push({ id: `a${toolCallId}`, type: "message", message: { role: "assistant", content: [{ type: "toolCall", id: toolCallId, name: "codemode", arguments: {} }] } });
		await call("codemode", toolCallId, {});
		const blocks: boolean[] = [];
		for (const [index, [toolName, input, tokens]] of calls.entries()) {
			const nestedId = `${toolCallId}/${index}`;
			const result = await call(toolName, nestedId, input, toolCallId);
			const block = Boolean(result?.block);
			if (block) reasons.push(result?.reason ?? "");
			blocks.push(block);
			await ext.fire("tool_result", { toolName, toolCallId: nestedId, parentToolCallId: toolCallId, input, content: text(block ? 0 : tokens), isError: block });
			await ext.fire("tool_execution_end", { toolName, toolCallId: nestedId, parentToolCallId: toolCallId, result: { content: text(block ? 0 : tokens) }, isError: block });
		}
		await land("codemode", toolCallId, {}, text(0), false, { nestedCalls: { calls: calls.map(([name], index) => ({ id: `${toolCallId}/${index}`, name, status: blocks[index] ? "error" : "done" })), complete: true } });
		return blocks;
	};
	const work = async (count: number, tokens = 400) => {
		for (let index = 0; index < count; index++) if (await run("bash", { command: `ls ${index}` }, tokens)) throw new Error(`work call ${index} was blocked`);
	};
	return { ext, entries, edits, sessionManager, call, land, attempt, run, script, work };
}
