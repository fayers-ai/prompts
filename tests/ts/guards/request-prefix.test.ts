// Fails when a pi extension's per-request hook sends anything but the saved session messages and system prompt, as an unsaved change breaks the prompt cache on every turn.
import assert from "node:assert/strict";
import fs from "node:fs";
import { join } from "node:path";
import { afterAll, describe, test } from "vitest";
import { getCurrentSystemMessage } from "@earendil-works/pi-ai";
import { noteReceipt } from "../../../src/llm_prompts/prompts/pi/extensions/llm-prompts/context-dedupe.ts";
import { type LoadedExtension, loadExtension, restoreMocks, tempDir, useEnv } from "../helpers.ts";

const EXTENSIONS_DIR = join(import.meta.dirname, "../../../src/llm_prompts/prompts/pi/extensions");
const extensions = fs
	.readdirSync(EXTENSIONS_DIR, { withFileTypes: true })
	.flatMap((entry) => (entry.isFile() && entry.name.endsWith(".ts") ? [entry.name.slice(0, -3)] : entry.isDirectory() && fs.existsSync(join(EXTENSIONS_DIR, entry.name, "index.ts")) ? [`${entry.name}/index`] : []))
	.sort();

/** `<extension>:<event>` hooks that may change the request, each with its reason. */
const ALLOWED: Record<string, string> = {};

type Message = Record<string, any>;
const text = (role: string, body: string, timestamp: number) => ({ role, content: [{ type: "text", text: body }], timestamp });
const NOTE = "Memory hook: write the decision you just made to memory before your next tool call, with its provenance.";
const note = (timestamp: number) => ({ role: "custom", customType: "no-yap", content: NOTE, display: false, timestamp });
const turns = Array.from({ length: 6 }, (_, turn) => [text("user", `step ${turn} in /repo`, 2000 + turn * 10), text("assistant", `done ${turn}`, 2001 + turn * 10)]).flat();
const conversation: Message[] = [text("user", "fix the bug in /repo", 1000), note(1001), text("assistant", "asks a1 pinned", 1002), ...turns, note(3000)];
const system = { role: "system", content: "You are a coding agent.", toolsAdded: [{ name: "read", description: "Read a file", parameters: { type: "object" } }], timestamp: 0 };
let ids = 0;
const message = (body: object) => ({ type: "message", id: `e${ids++}`, message: body });
const branch = [
	...conversation.slice(0, 3).map(message),
	{ type: "custom", id: `e${ids++}`, customType: "pending-asks", data: { action: "add", id: "a1", text: "use A or B?" } },
	{ type: "compaction", id: `e${ids++}`, summary: "earlier work", firstKeptEntryId: "e0", tokensBefore: 1000 },
	...conversation.slice(3).map(message),
];
const projection = branch.flatMap((entry) => ("message" in entry ? [{ sourceEntry: entry, messages: [entry.message] }] : []));
const messages = [system, ...conversation];
const payloadOf = (sent: Message[]) => ({ model: "m", system: system.content, tools: system.toolsAdded, messages: sent.filter((sentMessage) => sentMessage.role !== "system") });

const same = (left: Message[], right: Message[]) => left.length === right.length && left.every((item, at) => item === right[at]);

/** Runs the request hooks as pi does, `context` then `context_with_system` then `before_provider_request`, and returns the messages and the provider payload sent. */
async function send(name: string, ext: LoadedExtension, ctx: unknown): Promise<{ messages: Message[]; payload: unknown }> {
	const handlers = (event: string) => (ALLOWED[`${name}:${event}`] ? [] : (ext.handlers[event] ?? []));
	let current: Message[] = structuredClone(messages);
	for (const handler of handlers("context")) {
		const visible = current.filter((item) => item.role !== "system");
		const snapshot = visible.slice();
		const returned = ((await handler({ type: "context", messages: visible }, ctx)) as { messages?: Message[] } | undefined)?.messages ?? visible;
		if (!same(returned, snapshot)) current = [getCurrentSystemMessage(current as never), ...returned].filter(Boolean) as Message[];
	}
	for (const handler of handlers("context_with_system")) current = ((await handler({ type: "context_with_system", messages: current }, ctx)) as { messages?: Message[] } | undefined)?.messages ?? current;
	let payload: unknown = payloadOf(current);
	for (const handler of handlers("before_provider_request")) payload = (await handler({ type: "before_provider_request", payload }, ctx)) ?? payload;
	return { messages: current, payload };
}

async function load(name: string) {
	const ext = await loadExtension(name);
	const ctx = ext.makeCtx({ cwd: tempDir("request-prefix-cwd"), sessionManager: { ...ext.ctx.sessionManager, getBranch: () => branch, getEntries: () => branch, buildSessionProjection: () => ({ entries: projection }) } as any });
	return { ext, ctx };
}

describe("per-request hooks send only the saved session messages and system prompt", () => {
	useEnv(() => ({ PI_CODING_AGENT_DIR: tempDir("request-prefix"), CONTEXT_DEDUPE: "dry" }));
	afterAll(restoreMocks);

	for (const name of extensions)
		test(name, async () => {
			const { ext, ctx } = await load(name);
			for (let request = 1; request <= 2; request++) {
				const sent = await send(name, ext, ctx);
				const advice = `Save it to the session instead, or add its "${name}:<event>" hook to ALLOWED with its reason.`;
				assert.deepEqual(sent.messages, messages, `${name} changed the messages of request ${request}. ${advice}`);
				assert.deepEqual(sent.payload, payloadOf(messages), `${name} changed the provider payload of request ${request}. ${advice}`);
			}
		});
});

describe("context-dedupe with CONTEXT_DEDUPE=on", () => {
	useEnv(() => ({ PI_CODING_AGENT_DIR: tempDir("request-prefix"), CONTEXT_DEDUPE: "on" }));
	afterAll(restoreMocks);

	test("sends the same receipt for a repeated note on every request", async () => {
		const { ext, ctx } = await load("llm-prompts/context-dedupe");
		const expected = messages.map((item) => (item === messages.at(-1) ? { ...item, content: noteReceipt(branch[1].id) } : item));
		for (let request = 1; request <= 2; request++) assert.deepEqual((await send("context-dedupe", ext, ctx)).messages, expected);
	});
});

describe("bash-cwd after a cd", () => {
	useEnv(() => ({ PI_CODING_AGENT_DIR: tempDir("request-prefix") }));
	afterAll(restoreMocks);

	test("keeps every tool definition the model sees byte-identical", async () => {
		const cwd = tempDir("request-prefix-cd");
		fs.mkdirSync(join(cwd, "sub"));
		const { ext } = await load("llm-prompts/shell/bash-cwd");
		const seen = () => JSON.stringify(Object.values(ext.tools).map(({ name, description, promptSnippet, promptGuidelines, parameters }) => ({ name, description, promptSnippet, promptGuidelines, parameters })));
		const before = seen();
		await ext.fire("session_start", { type: "session_start", reason: "startup" }, ext.makeCtx({ cwd }));
		await ext.callTool("bash", { command: "cd sub" }, ext.makeCtx({ cwd }));
		assert.equal(seen(), before);
		assert.deepEqual(ext.handlers.context ?? [], []);
	});
});
