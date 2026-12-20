import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { loadExtension } from "./helpers.ts";

type Sections = Record<string, string | null>;

const system = (timestamp: number, sections: Sections, content = "") => ({ role: "system", content, sections, timestamp });
const user = (timestamp: number) => ({ role: "user", content: "hi", timestamp });
const entries = (...messages: any[]) => messages.map((message) => (message.type ? message : { type: "message", message }));
const folded = (messages: any[]) => {
	const sections = new Map<string, string>();
	for (const message of messages.filter((m) => m.role === "system"))
		for (const [name, text] of Object.entries<string | null>(message.sections ?? {})) text === null ? sections.delete(name) : sections.set(name, text);
	return Object.fromEntries(sections);
};

const LEAD = system(1, { skills: "S", custom: "C" }, "base");
const FOLDING_MODEL = { api: "anthropic-messages", compat: {} };
const { module } = await loadExtension("prompt-cache-stabilizer");

describe("stabilizeSystemMessages", () => {
	const stabilize = (messages: object[], triggered: boolean, since = 0) => module.stabilizeSystemMessages(messages, { triggered, since });

	test("a removal with a later re-add is dropped even when prompted", () => {
		const out = stabilize([LEAD, system(3, { custom: null }), user(4), system(5, { custom: "C" })], false);
		assert.deepEqual(out.slice(1).filter((m: any) => m.role === "system").map((m: any) => m.sections), [{ custom: "C" }]);
	});

	for (const [label, messages, triggered, since] of [
		["built-in", [LEAD, user(2), system(3, { skills: null })], true, 2],
		["before-prompt", [LEAD, system(1, { custom: null }), user(2)], true, 2],
		["update", [LEAD, user(2), system(3, { custom: "C2" })], true, 2],
	] as const) {
		test(`a legitimate removal is left alone: ${label}`, () => {
			assert.equal(stabilize([...messages], triggered, since), undefined);
		});
	}

	test("a later built-in section change is dropped but a tools change is kept", () => {
		const out = stabilize([LEAD, user(2), system(3, { project_context: "P2", tools: "T2" })], false);
		assert.deepEqual(out.filter((m: any) => m.role === "system").map((m: any) => m.sections), [LEAD.sections, { tools: "T2" }]);
	});

	test("a restart's full copy of unchanged sections, tools and rules included, is dropped", () => {
		const head = system(1, { tools: "T", rules: "R", skills: "S" });
		const out = stabilize([head, user(2), system(3, { tools: "T", rules: "R", skills: "S", extra: "D" })], false);
		assert.deepEqual(out.filter((m: any) => m.role === "system").slice(1).map((m: any) => m.sections), [{ extra: "D" }]);
		assert.equal(stabilize([head, user(2), system(3, { tools: "T", rules: "R", skills: "S" })], false)?.filter((m: any) => m.role === "system").length, 1);
	});

	test("the leading system message is never changed", () => {
		assert.equal(stabilize([system(1, { custom: null }), system(2, { custom: "C" })], true), undefined);
	});
});

async function handle(model: object, messages: object[], prompted: boolean, branch: object[] = []) {
	const ext = await loadExtension("prompt-cache-stabilizer");
	const ctx = (entriesOf: object[]) => ext.makeCtx({ model, sessionManager: { getBranch: () => entries(...entriesOf) } as any });
	await ext.fire("session_start", {}, ctx([user(2), system(3, {})]));
	if (prompted) await ext.fire("before_agent_start");
	await ext.fire("agent_start");
	return ext.fire("context_with_system", { messages }, ctx(branch));
}

describe("handler", () => {
	for (const [label, model, prompted, dropped] of [
		["folds", FOLDING_MODEL, false, true],
		["bedrock", { api: "bedrock-converse-stream", compat: { supportsMidConvoSystemMessages: true } }, false, true],
		["mid-convo", { api: "anthropic-messages", compat: { supportsMidConvoSystemMessages: true } }, false, false],
		["prompted-run", FOLDING_MODEL, true, false],
	] as const) {
		test(`removals are dropped only in triggered runs on folding models: ${label}`, async () => {
			const out = await handle(model, [LEAD, user(2), system(5, { custom: null })], prompted);
			assert.equal(out !== undefined, dropped);
			if (out) assert.deepEqual(folded(out.messages), folded([LEAD]));
		});
	}
});

describe("system messages after a fold", () => {
	const assistant = { role: "assistant", content: [{ type: "text", text: "ok" }], timestamp: 4 };
	const misplaced = (messages: any[]) => messages.some((m, i) => i > 0 && m.role === "system" && !["user", "custom", "toolResult", "system"].includes(messages[i - 1].role));

	test("a system message left after an assistant message moves after the next user message", async () => {
		const notice = system(5, { custom: "N" });
		const out = await handle(MID_CONVO_MODEL, [LEAD, user(2), assistant, notice, user(6)], false);
		assert.ok(out);
		assert.equal(misplaced(out.messages), false);
		assert.deepEqual(out.messages.map((m: any) => m.role), ["system", "user", "assistant", "user", "system"]);
	});

	test("a system message with no user message after it is held back", async () => {
		const out = await handle(MID_CONVO_MODEL, [LEAD, user(2), assistant, system(5, { custom: "N" })], false);
		assert.ok(out);
		assert.equal(misplaced(out.messages), false);
	});

	test("well-placed messages are left alone", async () => {
		assert.equal(await handle(MID_CONVO_MODEL, [LEAD, user(2), system(5, { custom: "N" }), assistant, user(6)], false), undefined);
	});
});

describe("merged head", () => {
	const head = (sections: Sections) => system(1, sections, "base");
	const branch = [LEAD, user(2), system(3, { custom: null })];

	test("a dropped removal is restored in the merged head", async () => {
		const out = await handle(FOLDING_MODEL, [head({ skills: "S" }), user(2)], false, branch);
		assert.deepEqual(out.messages, [head({ skills: "S", custom: "C" }), user(2)]);
	});

	test("a built-in section change applies in the merged head after compaction", async () => {
		const compacted = head({ skills: "S", custom: "C", project_context: "P2" });
		const history = [LEAD, user(2), system(3, { project_context: "P2" }), { type: "compaction", systemMessage: compacted }];
		assert.equal(await handle(FOLDING_MODEL, [compacted, user(5)], false, history), undefined);
	});

	test("a reinstall's project_context change with tool description changes keeps the frozen project_context after compaction", async () => {
		const compacted = head({ skills: "S", project_context: "P1" });
		const tool = (description: string) => ({ name: "work", description, parameters: {} });
		const reinstall = { ...system(5, { project_context: "P2" }), toolsAdded: [tool("new")], toolsRemoved: [tool("old")] };
		const history = [{ type: "compaction", systemMessage: compacted }, user(4), reinstall];
		const out = await handle(FOLDING_MODEL, [compacted, user(4), reinstall, user(6)], true, history);
		assert.equal(folded(out.messages).project_context, "P1");
	});

	for (const [label, prompted, sections] of [
		["head-not-from-branch", false, { skills: "S", other: "O" }],
	] as const) {
		test(`the merged head is left alone when legitimate: ${label}`, async () => {
			assert.equal(await handle(FOLDING_MODEL, [head(sections), user(2)], prompted, branch), undefined);
		});
	}
});

const MID_CONVO_MODEL = { api: "anthropic-messages", compat: { supportsMidConvoSystemMessages: true } };
const cwdSection = (path: string) => `<cwd>\n${path}\n</cwd>`;
const withCwd = (path: string) => [system(1, { skills: "S", cwd: cwdSection(path) }, "base"), user(2)];
const systemText = (messages: any[]) => JSON.stringify([messages.filter((m) => m.role === "system").map((m) => m.content), folded(messages)]);

describe("cwd move", () => {
	test("system text is identical across working directories", async () => {
		for (const model of [FOLDING_MODEL, MID_CONVO_MODEL]) {
			const outs = [];
			for (const path of ["/work/one", "/work/two"]) {
				const out = await handle(model, withCwd(path), true);
				assert.ok(out);
				outs.push(out.messages);
			}
			assert.equal(systemText(outs[0]), systemText(outs[1]));
			assert.ok(!systemText(outs[0]).includes("cwd"));
		}
	});

	test("a startup turn before the first user message sends the same system text and cwd placement as the next turn", async () => {
		const startup = [system(1, { skills: "S", cwd: cwdSection("/work") }, "base"), { role: "custom", customType: "notice", content: "n", timestamp: 2 }];
		const first = (await handle(MID_CONVO_MODEL, startup, true))?.messages;
		const second = (await handle(MID_CONVO_MODEL, [...startup, { role: "assistant", content: "x", timestamp: 3 }, user(4)], true))?.messages;
		assert.ok(first && second);
		assert.equal(systemText(first), systemText(second));
		assert.ok(!systemText(first).includes("cwd"));
		assert.deepEqual(second.slice(0, first.length), first);
	});
});

describe("server listings", () => {
	test("server listings stay frozen and a late server line is sent once in the next message", async () => {
		const first = system(1, { mcp_servers: "<mcp_servers>\n- mcp__a (codemode): A\n- mcp__human (codemode): H\n</mcp_servers>", codemode: "<codemode>\n- mcp__a\n</codemode>" }, "base");
		const late = "<mcp_servers>\n- mcp__a (codemode): A\n- mcp__human (codemode)\n- mcp__b (codemode): B\n</mcp_servers>";
		const history = [first, user(2), system(3, { mcp_servers: late }), user(4), system(5, { codemode: null }), user(6)];
		const out = (await handle(FOLDING_MODEL, history, true)).messages;
		assert.deepEqual(folded(out), first.sections);
		assert.deepEqual(out.filter((m: any) => m.role === "user").map((m: any) => m.content), [
			"hi",
			[{ type: "text", text: "hi" }, { type: "text", text: "<mcp_servers>\n- mcp__b (codemode): B\n</mcp_servers>" }],
			"hi",
		]);
	});
});

describe("cwd change", () => {
	const toolResult = { role: "toolResult", content: "ok", timestamp: 5 };
	const textOf = (message: any) => JSON.stringify(message.content);

	test("the changed cwd stays in the first message after the change across later turns", async () => {
		const history = [...withCwd("/work/main"), system(3, { cwd: cwdSection("/work/other") }), user(4)];
		const turnOne = (await handle(MID_CONVO_MODEL, history, true)).messages;
		const turnTwo = (await handle(MID_CONVO_MODEL, [...history, toolResult, user(6)], true)).messages;
		assert.deepEqual(turnOne.find((m: any) => m.role === "user").content[0], { type: "text", text: cwdSection("/work/main") });
		assert.equal(textOf(turnOne.at(-1)), JSON.stringify([{ type: "text", text: "hi" }, { type: "text", text: cwdSection("/work/other") }]));
		assert.equal(textOf(turnTwo[turnOne.length - 1]), textOf(turnOne.at(-1)));
	});

	test("a changed cwd with no later user message is added to the first message after the change", async () => {
		const history = [...withCwd("/work/main"), system(3, { cwd: cwdSection("/work/other") }), toolResult];
		const out = (await handle(MID_CONVO_MODEL, history, true)).messages;
		assert.ok(textOf(out.at(-1)).includes(JSON.stringify(cwdSection("/work/other")).slice(1, -1)));
	});

	test("a changed cwd stays in the same message across tool loop requests", async () => {
		const history = [...withCwd("/work/main"), system(3, { cwd: cwdSection("/work/other") }), toolResult];
		const first = (await handle(MID_CONVO_MODEL, history, true)).messages;
		const second = (await handle(MID_CONVO_MODEL, [...history, { role: "assistant", content: "x", timestamp: 6 }, { ...toolResult, timestamp: 7 }], true)).messages;
		assert.equal(textOf(second[2]), textOf(first[2]));
		assert.ok(textOf(second.at(-1)) === JSON.stringify("ok"));
	});

	test("a changed cwd adds no user message when the last message is a tool result", async () => {
		const history = [...withCwd("/work/main"), system(3, { cwd: cwdSection("/work/other") }), toolResult];
		const out = (await handle(MID_CONVO_MODEL, history, true)).messages;
		assert.deepEqual(out.map((m: any) => m.role), ["system", "user", "toolResult"]);
	});

	test("a cwd that returns after a removal is added to the first message after the change", async () => {
		const history = [...withCwd("/work/main"), system(3, { cwd: null }), user(4), system(5, { cwd: cwdSection("/work/main") }), user(6)];
		const out = (await handle(MID_CONVO_MODEL, history, true)).messages;
		assert.equal(textOf(out.at(-1)), JSON.stringify([{ type: "text", text: "hi" }, { type: "text", text: cwdSection("/work/main") }]));
	});
});

describe("prefix drift alarm", () => {
	const payload = (system: string, tools: string[]) => ({ system: [{ text: system }], toolConfig: { tools: tools.map((name) => ({ toolSpec: { name } })) } });

	async function drift(...requests: { payload: object; branch?: object[] }[]) {
		const ext = await loadExtension("prompt-cache-stabilizer");
		let branch: object[] = [];
		const ctx = ext.makeCtx({ sessionManager: { getBranch: () => entries(...branch) } as any });
		for (const request of requests) {
			branch = request.branch ?? branch;
			await ext.fire("before_provider_request", { payload: request.payload }, ctx);
		}
		return ctx.notices.map(([message]) => message);
	}

	test("a changed tool list is reported once", async () => {
		const notices = await drift({ payload: payload("S", ["a"]) }, { payload: payload("S", ["a", "b"]) }, { payload: payload("S", ["a", "b"]) });
		assert.deepEqual(notices, ["prefix changed: tools"]);
	});

	test("a changed tool list in the anthropic-messages shape is reported", async () => {
		const notices = await drift({ payload: { system: "S", tools: [{ name: "a" }] } }, { payload: { system: "S", tools: [{ name: "b" }] } });
		assert.deepEqual(notices, ["prefix changed: tools"]);
	});

	test("a tool list added or dropped after the first request is reported", async () => {
		const notices = await drift({ payload: { system: "S" } }, { payload: { system: "S", tools: [{ name: "a" }] } }, { payload: { system: "S" } });
		assert.deepEqual(notices, ["prefix changed: tools", "prefix changed: tools"]);
	});

	test("a changed instructions or leading developer input item in the openai-responses shape is reported", async () => {
		const input = (text: string) => [{ role: "developer", content: text }, { role: "user", content: "hi" }];
		const notices = await drift(
			{ payload: { instructions: "S", input: input("D") } },
			{ payload: { instructions: "S2", input: [...input("D"), { role: "assistant", content: "ok" }] } },
			{ payload: { instructions: "S2", input: input("D2") } },
		);
		assert.deepEqual(notices, ["prefix changed: instructions", "prefix changed: input"]);
	});

	test("a change after a new system entry is a known patch", async () => {
		const notices = await drift({ payload: payload("S", ["a"]) }, { payload: payload("S2", ["a"]), branch: [system(3, { custom: "C" })] });
		assert.deepEqual(notices, []);
	});
});

describe("prefix after a directory switch", () => {
	const flag = Symbol.for("llm-prompts.cd-switch");
	const payload = (tools: string[]) => ({ system: [{ text: "S" }], toolConfig: { tools: tools.map((name) => ({ toolSpec: { name } })) } });
	const store = globalThis as unknown as Record<symbol, unknown>;

	async function afterSwitch(next: string[]) {
		store[flag] = { prefix: { system: JSON.stringify(payload(["a"]).system), tools: JSON.stringify(payload(["a"]).toolConfig.tools) }, switching: true };
		try {
			const ext = await loadExtension("prompt-cache-stabilizer");
			const ctx = ext.makeCtx();
			await ext.fire("session_start", { reason: "resume" }, ctx);
			await ext.fire("before_provider_request", { payload: payload(next) }, ctx);
			return ctx.notices.map(([message]) => message);
		} finally {
			delete store[flag];
		}
	}

	test("a prefix changed by the switch is reported", async () => {
		assert.deepEqual(await afterSwitch(["a", "b"]), ["prefix changed by the directory switch: tools"]);
	});

	test("an unchanged prefix after the switch is not reported", async () => {
		assert.deepEqual(await afterSwitch(["a"]), []);
	});
});

describe("tool freezing", () => {
	const tool = (name: string, description: string) => ({ name, description, parameters: {} });
	const toolMessage = (timestamp: number, added: object[], removed: object[] = []) => ({ ...system(timestamp, {}), toolsAdded: added, toolsRemoved: removed });
	const toolChanges = (messages: any[]) => messages.filter((m) => m.role === "system").map((m) => [m.toolsAdded ?? [], m.toolsRemoved ?? []]);

	test("a description-only change sends no tool change", async () => {
		const messages = [toolMessage(1, [tool("work", "old")]), user(2), toolMessage(3, [tool("work", "new")], [tool("work", "old")]), user(4)];
		const out = await handle(MID_CONVO_MODEL, messages, true);
		assert.deepEqual(toolChanges(out?.messages ?? messages), [[[tool("work", "old")], []]]);
	});

	test("a really added or removed tool still reaches the model", async () => {
		const messages = [
			toolMessage(1, [tool("work", "old"), tool("gone", "g")]),
			user(2),
			toolMessage(3, [tool("work", "new"), tool("fresh", "f")], [tool("work", "old"), tool("gone", "g")]),
			user(4),
		];
		const out = await handle(MID_CONVO_MODEL, messages, true);
		assert.deepEqual(toolChanges(out?.messages ?? messages)[1], [[tool("fresh", "f")], [tool("gone", "g")]]);
	});
});
