import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { initTheme } from "@earendil-works/pi-coding-agent";
import { renderFold } from "../../src/llm_prompts/prompts/pi/extensions/checkpoint.ts";
import { BYTES_PER_TOKEN } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/tokens.ts";
import { forksAgentDir, loadExtension, useEnv } from "./helpers.ts";

type Details = Record<string, unknown>;
const entry = (id: string, message: object) => ({ id, type: "message", message });
const call = (id: string, ...calls: [string, string, object][]) =>
	entry(id, { role: "assistant", content: calls.map(([callId, name, args]) => ({ type: "toolCall", id: callId, name, arguments: args })) });
const result = (id: string, callId: string, toolName: string, text: string, details?: Details) =>
	entry(id, { role: "toolResult", toolCallId: callId, toolName, content: [{ type: "text", text }], details, isError: false });
const mark = (id: string, callId: string, name: string) => result(id, callId, "checkpoint", `marked ${name}`, { action: "mark", name });
const rewindResult = (id: string, callId: string, target: string, mode = "summary") =>
	result(id, callId, "checkpoint", "rewinding", { action: "rewind", target, mode, summary: "S" });
const fold = (id: string, text: string) => ({ id, type: "custom_message", message: { role: "custom", customType: "checkpoint-fold", content: text } });

async function load(entries: any[], omitted: string[] = [], shape?: string, projected: any[] = entries) {
	const ext = await loadExtension("checkpoint", { agentDir: forksAgentDir(shape ? { foldShape: shape } : {}), pi: { getSettings: () => ({}) } });
	const sessionManager = {
		getBranch: () => entries,
		buildSessionProjection: () => ({ entries: projected.map((e) => ({ sourceEntry: e, messages: omitted.includes(e.id) ? [] : [e.message] })) }),
	};
	return { ext, ctx: ext.makeCtx({ sessionManager: sessionManager as any }) };
}

async function endTurn(ext: any, ctx: any, rewind: any, turn: { messageEntryId: string; resultIds: string[]; results?: any[] }) {
	const toolResults = turn.results ?? [rewind.message];
	return ext.fire("turn_end", { toolResults, toolResultEntryIds: turn.resultIds, messageEntryId: turn.messageEntryId, entries: [] }, ctx);
}

const nulled = (out: any) => out.entries.filter((e: any) => e.replacement === null).map((e: any) => e.targetId);
const TWO_MARKS = [
	entry("u0", { role: "user", content: "go" }),
	call("a1", ["c1", "checkpoint", { action: "mark" }]),
	mark("r1", "c1", "a"),
	call("a2", ["c2", "read", { path: "x" }]),
	result("r2", "c2", "read", "file text"),
	call("a3", ["c3", "checkpoint", { action: "mark" }]),
	mark("r3", "c3", "b"),
	call("a4", ["c4", "read", { path: "y" }]),
	result("r4", "c4", "read", "other text"),
	call("a5", ["c5", "checkpoint", { action: "rewind" }]),
];

describe("checkpoint tool", () => {
	test("marks get default names that skip visible ones, and a duplicate name errors", async () => {
		const { ext, ctx } = await load([]);
		assert.match((await ext.callTool("checkpoint", { action: "mark" }, ctx)).content[0].text, /"m1" marked/);
		const withMark = await load([call("a1", ["c1", "checkpoint", {}]), mark("r1", "c1", "m1")]);
		assert.match((await withMark.ext.callTool("checkpoint", { action: "mark" }, withMark.ctx)).content[0].text, /"m2" marked \(marks: m1, m2\)/);
		await assert.rejects(withMark.ext.callTool("checkpoint", { action: "mark", name: "m1" }, withMark.ctx), /exists/);
		assert.equal(ext.tools.checkpoint.executionMode, "sequential", "marks run one at a time so parallel marks cannot share a name");
	});

	test("a rewind defaults to the latest mark, rejects unknown or folded marks, and folds raw when the summary is far longer than the steps it folds", async () => {
		const { ext, ctx } = await load(TWO_MARKS, ["r3"]);
		assert.equal((await ext.callTool("checkpoint", { action: "rewind", summary: "x".repeat(60) }, ctx)).details.target, "a");
		await assert.rejects(ext.callTool("checkpoint", { action: "rewind", target: "b", summary: "s" }, ctx), /unknown checkpoint "b".*a/);
		await assert.rejects(load([]).then(({ ext, ctx }) => ext.callTool("checkpoint", { action: "rewind", summary: "s" }, ctx)), /no marks to rewind to\. Target a mark \(none yet\), -N/);
		const rewindTo = (target: string, summary: string) => ext.tools.checkpoint.execute("c5", { action: "rewind", target, summary }, undefined, undefined, ctx);
		const long = await rewindTo("a", "x".repeat(2100));
		assert.equal(long.details.mode, "raw");
		assert.match(long.content[0].text, /^rewinding to "a" in raw mode: the summary has ~840 tokens, more than 500 over the ~24 tokens of the steps it folds\.$/);
		await assert.rejects(rewindTo("a", ""), /needs a summary/);
		assert.equal((await rewindTo("a", "x".repeat(400))).details.target, "a", "a summary a little longer than the steps it folds is kept");
	});

	for (const shape of [undefined, "result"])
		test(`a raw fallback projects the raw results without the oversized summary in ${shape ?? "message"} shape`, async () => {
			const summary = "x".repeat(2100);
			const entries = [...TWO_MARKS.slice(0, -1), call("a5", ["c5", "checkpoint", { action: "rewind", target: "a", summary }])];
			const { ext, ctx } = await load(entries, [], shape);
			const { content, details } = await ext.tools.checkpoint.execute("c5", { action: "rewind", target: "a", summary }, undefined, undefined, ctx);
			const rewind = result("r5", "c5", "checkpoint", content[0].text, details);
			entries.push(rewind);
			const out = await endTurn(ext, ctx, rewind, { messageEntryId: "a5", resultIds: ["r5"] });
			const edits = new Map(out.entries.filter((e: any) => e.type === "context_edit").map((e: any) => [e.targetId, e.replacement]));
			const projected = [
				...entries.flatMap((e: any) => (!edits.has(e.id) ? [e.message] : edits.get(e.id) ? [{ ...e.message, ...(edits.get(e.id) as object) }] : [])),
				...out.entries.filter((e: any) => e.type === "custom_message"),
			];
			assert.ok(!JSON.stringify(projected).includes(summary));
			assert.match(JSON.stringify(projected), /checkpoint raw to .*other text/);
		});

	test("a rewind folds each finished fork's entry in a fork results message to its OUTCOME line and ref, and keeps the other entries", async () => {
		const content = "[fork fixer done] long report\nmore report\n[fork scout blocked-on-user] ASK: which?\n1 fork running.";
		const forks = [
			{ name: "fixer", outcome: "done", state: "done", ref: "rc-fork-fixer-1", replyRef: "https://example.test/pr/7" },
			{ name: "scout", outcome: "blocked-on-user", state: "blocked-on-user", ref: "rc-fork-scout-2" },
		];
		const results = { id: "w1", type: "custom_message", message: { role: "custom", customType: "pi-context-results", content, details: { forks, footer: "1 fork running." } } };
		const entries = [...TWO_MARKS.slice(0, 4), results, ...TWO_MARKS.slice(4), rewindResult("r5", "c5", "a")];
		const { ext, ctx } = await load(entries);
		const out = await endTurn(ext, ctx, rewindResult("r5", "c5", "a"), { messageEntryId: "a5", resultIds: ["r5"] });
		const edit = out.entries.find((e: any) => e.targetId === "w1");
		assert.equal(edit.replacement.content[0].text, '[fork fixer: OUTCOME done ref:https://example.test/pr/7; result_fetch({ref:"rc-fork-fixer-1"}) resends it]\n[fork scout blocked-on-user] ASK: which?\n1 fork running.');
	});

	test("an error result is never folded", async () => {
		const { ext, ctx } = await load([...TWO_MARKS, rewindResult("r5", "c5", "a")]);
		const failed = { ...(rewindResult("r5", "c5", "a").message as object), isError: true };
		assert.equal(await endTurn(ext, ctx, { message: failed }, { messageEntryId: "a5", resultIds: ["r5"] }), undefined);
	});
});

describe("folding to the first of two marks", () => {
	const fixture = (shape?: string) => load([...TWO_MARKS, rewindResult("r5", "c5", "a")], [], shape);

	test("separate shape omits everything after the target and adds a fold message", async () => {
		const { ext, ctx } = await fixture();
		const out = await endTurn(ext, ctx, rewindResult("r5", "c5", "a"), { messageEntryId: "a5", resultIds: ["r5"] });
		assert.deepEqual(nulled(out), ["a2", "r2", "a3", "r3", "a4", "r4", "a5", "r5"]);
		assert.match(out.entries.at(-1).content, /to "a"\] The steps since mark "a" were run.*Their outcome:\nS\n\nMarks removed with them: b\.\n\nKeep using checkpoints: rewind each finished task or detour, not just the last few calls\.$/s);
		assert.equal(out.entries.at(-1).type, "custom_message");
	});

	test("result shape keeps the rewind turn and puts the fold in its result", async () => {
		const { ext, ctx } = await fixture("result");
		const out = await endTurn(ext, ctx, rewindResult("r5", "c5", "a"), { messageEntryId: "a5", resultIds: ["r5"] });
		assert.deepEqual(nulled(out), ["a2", "r2", "a3", "r3", "a4", "r4"]);
		assert.equal(out.entries.at(-1).targetId, "r5");
		assert.match(out.entries.at(-1).replacement.content[0].text, /to "a"\] The steps since mark "a" were run.*Marks removed with them: b.*Keep using checkpoints/s);
	});
});

test("the fold names no removed marks when there are none", async () => {
	const entries = [call("a1", ["c1", "checkpoint", {}]), mark("r1", "c1", "a"), call("a2", ["c2", "checkpoint", {}]), rewindResult("r2", "c2", "a")];
	const { ext, ctx } = await load(entries);
	const out = await endTurn(ext, ctx, entries[3], { messageEntryId: "a2", resultIds: ["r2"] });
	assert.doesNotMatch(out.entries.at(-1).content, /Marks removed/);
	assert.match(out.entries.at(-1).content, /Their outcome:\nS\n\nKeep using checkpoints/);
});

test("a rewind whose mark turn is missing from the context changes nothing", async () => {
	const entries = [mark("r1", "c1", "a"), call("a2", ["c2", "checkpoint", {}]), rewindResult("r2", "c2", "a")];
	const { ext, ctx } = await load(entries);
	assert.equal(await endTurn(ext, ctx, entries[2], { messageEntryId: "a2", resultIds: ["r2"] }), undefined);
});

test("a raw fold in separate mode keeps the result of a tool called beside the rewind", async () => {
	const entries = [
		call("a1", ["c1", "checkpoint", {}]),
		mark("r1", "c1", "a"),
		call("a2", ["c2", "checkpoint", {}], ["c2b", "read", { path: "w" }]),
		rewindResult("r2", "c2", "a", "raw"),
		result("r2b", "c2b", "read", "BESIDE RAW"),
	];
	const { ext, ctx } = await load(entries);
	const out = await endTurn(ext, ctx, entries[3], { messageEntryId: "a2", resultIds: ["r2", "r2b"], results: [entries[3].message, entries[4].message] });
	assert.match(out.entries.at(-1).content, /\[read \{"path":"w"\}\]\nBESIDE RAW/);
	assert.doesNotMatch(out.entries.at(-1).content, /rewinding/);
	assert.deepEqual(nulled(out), ["a2", "r2", "r2b"]);
});

test("a sibling call in the mark turn stays on the kept side of the boundary", async () => {
	const entries = [
		call("a1", ["c1", "checkpoint", {}], ["c1b", "read", { path: "z" }]),
		mark("r1", "c1", "a"),
		result("r1b", "c1b", "read", "sibling"),
		call("a2", ["c2", "checkpoint", {}], ["c2b", "read", { path: "w" }]),
		rewindResult("r2", "c2", "a"),
		result("r2b", "c2b", "read", "rewind sibling"),
	];
	const { ext, ctx } = await load(entries, [], "result");
	const out = await endTurn(ext, ctx, entries[4], { messageEntryId: "a2", resultIds: ["r2", "r2b"], results: [entries[4].message, entries[5].message] });
	assert.deepEqual(nulled(out), []);
	assert.equal(out.entries.at(-1).targetId, "r2");
});

test("a raw fold keeps an earlier fold's text and not its omitted raw results", async () => {
	const entries = [
		call("a1", ["c1", "checkpoint", {}]),
		mark("r1", "c1", "a"),
		call("a2", ["c2", "read", { path: "x" }]),
		result("r2", "c2", "read", "INNER RAW"),
		fold("f1", "INNER FOLD\n\nKeep using checkpoints: rewind after each detour."),
		call("a3", ["c3", "read", { path: "y" }]),
		result("r3", "c3", "read", "OUTER RAW"),
		call("a4", ["c4", "checkpoint", {}]),
		rewindResult("r4", "c4", "a", "raw"),
	];
	const { ext, ctx } = await load(entries, ["a2", "r2"]);
	const out = await endTurn(ext, ctx, entries[8], { messageEntryId: "a4", resultIds: ["r4"] });
	const content = out.entries.at(-1).content;
	assert.match(content, /INNER FOLD[\s\S]*OUTER RAW/);
	assert.doesNotMatch(content, /INNER RAW|rewinding|after each detour/, "the old checkpoint reminder is stripped too");
	assert.deepEqual(nulled(out), ["f1", "a3", "r3", "a4", "r4"]);
});

test("a second rewind to the same mark keeps only the new summary", async () => {
	const first = [...TWO_MARKS.slice(0, 5), call("a5", ["c5", "checkpoint", {}]), result("r5", "c5", "checkpoint", "rewinding", { action: "rewind", target: "a", mode: "summary", summary: "FIRST" })];
	const once = await load(first);
	const foldText = (await endTurn(once.ext, once.ctx, first.at(-1), { messageEntryId: "a5", resultIds: ["r5"] })).entries.at(-1).content;
	const second = [...first, fold("f1", foldText), call("a6", ["c6", "read", { path: "y" }]), result("r6", "c6", "read", "y"), call("a7", ["c7", "checkpoint", {}]), rewindResult("r7", "c7", "a")];
	const twice = await load(second, ["a2", "r2", "a5", "r5"]);
	const out = await endTurn(twice.ext, twice.ctx, second.at(-1), { messageEntryId: "a7", resultIds: ["r7"] });
	assert.ok(nulled(out).includes("f1"));
	assert.match(out.entries.at(-1).content, /Their outcome:\nS\n\nKeep using checkpoints[^]*$/);
	assert.doesNotMatch(out.entries.at(-1).content, /FIRST|Earlier folds/);
});

describe("rewinding to a tool call", () => {
	const CALLS = [
		entry("u0", { role: "user", content: "go" }),
		call("a1", ["c1", "bash", { command: "ls" }]),
		result("r1", "c1", "bash", "files"),
		call("a2", ["c2", "read", { path: "x" }]),
		result("r2", "c2", "read", "x text"),
		call("a3", ["c3", "bash", { command: "pwd" }]),
		result("r3", "c3", "bash", "/"),
		call("a4", ["c4", "checkpoint", { action: "rewind" }]),
	];
	const rewind = (ext: any, ctx: any, target?: string) =>
		ext.tools.checkpoint.execute("c4", { action: "rewind", target, summary: "S" }, undefined, undefined, ctx);
	const foldTo = async (target: string) => {
		const entries = [...CALLS, rewindResult("r4", "c4", target)];
		const { ext, ctx } = await load(entries);
		return endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a4", resultIds: ["r4"] });
	};

	test("-N and <tool>#<n> pick a call counting back, without a mark", async () => {
		const { ext, ctx } = await load(CALLS);
		assert.equal((await rewind(ext, ctx, "-2")).details.target, "-2");
		assert.equal((await rewind(ext, ctx, "bash#2")).details.target, "bash#2");
	});

	test("a call target keeps that call and folds everything after it", async () => {
		assert.deepEqual(nulled(await foldTo("-2")), ["a3", "r3", "a4", "r4"]);
		const out = await foldTo("bash#2");
		assert.deepEqual(nulled(out), ["a2", "r2", "a3", "r3", "a4", "r4"]);
		assert.match(out.entries.at(-1).content, /to "bash#2"\] The steps since call "bash#2" were run/);
	});

	test("a call:<id> target keeps naming that call after more calls", async () => {
		const more = [...CALLS.slice(0, -1), call("a5", ["c5", "bash", { command: "ls" }]), result("r5", "c5", "bash", "x"), CALLS.at(-1)!];
		const { ext, ctx } = await load(more);
		assert.equal((await rewind(ext, ctx, "call:c3")).details.target, "call:c3");
		assert.equal((await rewind(ext, ctx, "call:c2")).details.target, "call:c2");
		const entries = [...more, rewindResult("r4", "c4", "call:c2")];
		const out = await endTurn((await load(entries)).ext, (await load(entries)).ctx, entries.at(-1), { messageEntryId: "a4", resultIds: ["r4"] });
		assert.deepEqual(nulled(out), ["a3", "r3", "a5", "r5", "a4", "r4"]);
	});

	test("a system-prompt update entry in the region is kept, not nulled", async () => {
		const entries = [...CALLS.slice(0, 5), entry("s1", { role: "system", content: "", toolsAdded: [] }), ...CALLS.slice(5), rewindResult("r4", "c4", "-2")];
		const { ext, ctx } = await load(entries);
		const out = await endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a4", resultIds: ["r4"] });
		assert.deepEqual(nulled(out), ["a3", "r3", "a4", "r4"]);
	});

	test("an unknown target lists the forms and the recent calls, and no marks gives a clear error", async () => {
		const { ext, ctx } = await load(CALLS);
		await assert.rejects(rewind(ext, ctx, "-9"), /-N.*<tool>#<n>.*call:<id>[\s\S]*-1 call:c3 bash \{"command":"pwd"\}[\s\S]*-3 call:c1 bash/);
		await assert.rejects(rewind(ext, ctx, "-9"), /only 3 calls visible/);
		await assert.rejects(rewind(ext, ctx, "call:c"), /unknown checkpoint "call:c"/);
		await assert.rejects(rewind(ext, ctx, "read#2"), /unknown checkpoint "read#2"/);
		await assert.rejects(rewind(ext, ctx), /no marks/);
	});
});

describe("rewinding to a built-in target", () => {
	const ENTRIES = [
		entry("u0", { role: "user", content: "go" }),
		call("a1", ["c1", "fork", { task: "t" }]),
		result("r1", "c1", "fork", "started fork fork-ab12cd (background)", { name: "fork-ab12cd" }),
		call("a2", ["c2", "read", { path: "x" }]),
		result("r2", "c2", "read", "x text"),
		fold("f1", "hook context"),
		entry("u1", { role: "user", content: "next" }),
		call("a3", ["c3", "codemode", { code: "fork twice" }]),
		result("r3", "c3", "codemode", "started fork w1 (background)\nwaiting cold worker w2 on opus (no shared context) (background)"),
		call("a4", ["c4", "bash", { command: "pwd" }]),
		result("r4", "c4", "bash", "first bash"),
		call("a5", ["c5", "fork", { name: "w1", task: "again" }]),
		result("r5", "c5", "fork", "started fork w1 (background)", { name: "w1" }),
		call("a6", ["c6", "bash", { command: "ls" }]),
		result("r6", "c6", "bash", "second bash"),
		call("a7", ["c7", "checkpoint", { action: "rewind" }]),
	];
	const AFTER_U1 = ["a3", "r3", "a4", "r4", "a5", "r5", "a6", "r6", "a7", "r7"];
	const rewind = (ext: any, ctx: any, target: string) => ext.tools.checkpoint.execute("c7", { action: "rewind", target, summary: "S" }, undefined, undefined, ctx);
	const foldTo = async (target: string, mode = "summary", shape?: string) => {
		const entries = [...ENTRIES, rewindResult("r7", "c7", target, mode)];
		const { ext, ctx } = await load(entries, [], shape);
		return endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a7", resultIds: ["r7"] });
	};

	test("user folds everything after the last user message", async () => {
		const out = await foldTo("user");
		assert.deepEqual(nulled(out), AFTER_U1);
		assert.match(out.entries.at(-1).content, /to "user"\] The steps since the last user message were run/);
	});

	test("user and turn skip a last user message with no work after it, such as a steer", async () => {
		const entries = [...ENTRIES.slice(0, -1), entry("u2", { role: "user", content: "steer" }), ENTRIES.at(-1)!, rewindResult("r7", "c7", "user")];
		const { ext, ctx } = await load(entries);
		const long = await ext.tools.checkpoint.execute("c7", { action: "rewind", target: "user", summary: "S".repeat(1300) }, undefined, undefined, ctx);
		assert.equal(long.details.mode, "summary");
		const out = await endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a7", resultIds: ["r7"] });
		assert.deepEqual(nulled(out), AFTER_U1);
		assert.match(out.entries.at(-1).content, /Their outcome:\nS/);
		entries[entries.length - 1] = rewindResult("r7", "c7", "turn");
		assert.deepEqual(nulled(await endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a7", resultIds: ["r7"] })), ["a1", "r1", "a2", "r2", "f1", ...AFTER_U1]);
	});

	test("turn folds the previous exchange and everything after it, keeping user messages", async () => {
		const out = await foldTo("turn");
		assert.deepEqual(nulled(out), ["a1", "r1", "a2", "r2", "f1", ...AFTER_U1]);
		assert.match(out.entries.at(-1).content, /The steps since the previous user message were run/);
	});

	test("turn with no earlier user message folds everything after the only user message", async () => {
		const entries = [...ENTRIES.slice(6), rewindResult("r7", "c7", "turn", "summary")];
		const { ext, ctx } = await load(entries);
		const out = await endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a7", resultIds: ["r7"] });
		assert.deepEqual(nulled(out), AFTER_U1);
		assert.match(out.entries.at(-1).content, /to "turn"\] The steps since the last user message were run/);
	});

	test("fork:<name> folds everything after the latest start of that fork, by a named, unnamed or codemode start", async () => {
		const latest = await foldTo("fork:w1");
		assert.deepEqual(nulled(latest), ["a6", "r6", "a7", "r7"]);
		assert.match(latest.entries.at(-1).content, /The steps since fork "w1" started were run/);
		assert.deepEqual(nulled(await foldTo("fork:fork-ab12cd")), ["a2", "r2", "f1", ...AFTER_U1]);
		assert.deepEqual(nulled(await foldTo("fork:w2")), AFTER_U1.slice(2));
	});

	test("fork:<name> resolves forks a codemode script returns as an array on one line, with names ending in a hyphen", async () => {
		const entries = [
			entry("u0", { role: "user", content: "go" }),
			call("a1", ["c1", "codemode", { code: "return [await tools.fork(a), await tools.fork(b)]" }]),
			result("r1", "c1", "codemode", JSON.stringify(["started fork w3 (background)", "started fork w- (background)", "started cold worker w4 on opus (no shared context) (background)"])),
			call("a2", ["c2", "checkpoint", { action: "rewind" }]),
		];
		const { ext, ctx } = await load(entries);
		for (const target of ["fork:w3", "fork:w4", "fork:w-"]) assert.equal((await rewind(ext, ctx, target)).details.target, target);
	});

	test("fork:<name> works in raw mode and in the result shape", async () => {
		const raw = await foldTo("fork:w1", "raw");
		assert.match(raw.entries.at(-1).content, /second bash/);
		assert.doesNotMatch(raw.entries.at(-1).content, /first bash/);
		const inResult = await foldTo("fork:w1", "summary", "result");
		assert.deepEqual(nulled(inResult), ["a6", "r6"]);
		assert.match(inResult.entries.find((e: any) => e.targetId === "r7").replacement.content[0].text, /to "fork:w1"\] The steps since fork "w1" started/);
	});

	test("an unknown target lists the built-in targets that resolve now and the forks to rewind to", async () => {
		const { ext, ctx } = await load(ENTRIES);
		assert.equal((await rewind(ext, ctx, "fork:w1")).details.target, "fork:w1");
		await assert.rejects(
			rewind(ext, ctx, "fork:w9"),
			/unknown checkpoint "fork:w9"\. Target a mark \(none yet\), `user` for the last user message, `turn` for the previous exchange, `fork:<name>` for the start of a fork \(fork:w1, fork:w2, fork:fork-ab12cd\), -N/,
		);
		const noUser = await load([call("a1", ["c1", "read", {}]), result("r1", "c1", "read", "x")]);
		assert.equal((await rewind(noUser.ext, noUser.ctx, "user")).details.target, "user", "user falls back to the first visible entry");
		const empty = await load([]);
		await assert.rejects(rewind(empty.ext, empty.ctx, "user"), /unknown checkpoint "user" \(no user message\)\. Target a mark \(none yet\), -N/);
		await assert.rejects(rewind(noUser.ext, noUser.ctx, "turn"), /unknown checkpoint "turn" \(no user message\)\. Target a mark \(none yet\), `user` for the last user message, -N/);
	});

	test("user with no visible user message falls back to the compaction summary, else the first visible entry", async () => {
		const compaction = { id: "k0", type: "compaction", message: { role: "compactionSummary", content: "sum" } };
		const entries = [entry("a0", { role: "assistant", content: [{ type: "text", text: "old" }] }), compaction, call("a1", ["c1", "read", {}]), result("r1", "c1", "read", "x"), call("a2", ["c2", "checkpoint", { action: "rewind" }])];
		const { ext, ctx } = await load(entries);
		const out = await ext.callTool("checkpoint", { action: "rewind", target: "user", summary: "S" }, ctx);
		assert.equal(out.details.target, "user");
	});

	test("a rewind to a mark made before a compaction says the compaction dropped it", async () => {
		const compaction = { id: "k0", type: "compaction", message: { role: "compactionSummary", content: "sum" } };
		const branch = [call("a1", ["c1", "checkpoint", { action: "mark" }]), mark("r1", "c1", "b4wait"), compaction, call("a2", ["c2", "read", {}])];
		const { ext, ctx } = await load(branch, [], undefined, [compaction, branch[3]]);
		await assert.rejects(rewind(ext, ctx, "b4wait"), /unknown checkpoint "b4wait" \(mark dropped by a compaction\)\. Target a mark \(none: dropped by a compaction\), `user`/);
		await assert.rejects(rewind(ext, ctx, "other"), /unknown checkpoint "other"\. Target a mark \(none: dropped by a compaction\), `user`/);
	});

	test("a mark made after a compaction and folded by a rewind gets no compaction reason", async () => {
		const compaction = { id: "k0", type: "compaction", message: { role: "compactionSummary", content: "sum" } };
		const branch = [compaction, call("a1", ["c1", "checkpoint", { action: "mark" }]), mark("r1", "c1", "late")];
		const { ext, ctx } = await load(branch, ["r1"]);
		await assert.rejects(rewind(ext, ctx, "late"), (error: Error) => /unknown checkpoint "late"\. Target a mark \(none yet\), `user`/.test(error.message));
	});

	test("a compaction in a session with no marks keeps none yet", async () => {
		const compaction = { id: "k0", type: "compaction", message: { role: "compactionSummary", content: "sum" } };
		const { ext, ctx } = await load([compaction, call("a1", ["c1", "read", {}])]);
		await assert.rejects(rewind(ext, ctx, "x"), /unknown checkpoint "x"\. Target a mark \(none yet\), `user`/);
	});

	test("mark rejects the reserved names user and turn", async () => {
		const { ext, ctx } = await load([]);
		for (const name of ["user", "turn"]) await assert.rejects(ext.callTool("checkpoint", { action: "mark", name }, ctx), /reserved/);
	});
});

test("a rewind keeps a user message sent after the target in context, in summary and raw mode", async () => {
	const entries = [...TWO_MARKS.slice(0, 3), entry("u1", { role: "user", content: "also answer this" }), ...TWO_MARKS.slice(3), rewindResult("r5", "c5", "a")];
	const { ext, ctx } = await load(entries);
	const out = await endTurn(ext, ctx, rewindResult("r5", "c5", "a"), { messageEntryId: "a5", resultIds: ["r5"] });
	assert.ok(!nulled(out).includes("u1"));
	assert.ok(nulled(out).includes("r2"));
	const raw = await load(entries.map((e) => (e.id === "r5" ? rewindResult("r5", "c5", "a", "raw") : e)));
	const rawOut = await endTurn(raw.ext, raw.ctx, rewindResult("r5", "c5", "a", "raw"), { messageEntryId: "a5", resultIds: ["r5"] });
	assert.ok(!nulled(rawOut).includes("u1"));
});

test("a rewind keeps the text of a reply already sent to the user, unmarked, says in the fold that it was sent, and drops its tool calls", async () => {
	const replied = entry("a2", { role: "assistant", content: [{ type: "thinking", thinking: "t" }, { type: "text", text: "A restart reloads pi." }, { type: "toolCall", id: "c2", name: "read", arguments: { path: "x" } }] });
	const entries = [entry("u0", { role: "user", content: "what would a restart do?" }), replied, result("r2", "c2", "read", "file text"), call("a3", ["c3", "checkpoint", { action: "rewind" }]), rewindResult("r3", "c3", "user")];
	const { ext, ctx } = await load(entries);
	const out = await endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a3", resultIds: ["r3"] });
	assert.deepEqual(nulled(out), ["r2", "a3", "r3"]);
	assert.deepEqual(out.entries.find((e: any) => e.targetId === "a2").replacement.content, [{ type: "text", text: "A restart reloads pi." }]);
	assert.match(out.entries.find((e: any) => e.type === "custom_message").content, /Your replies kept from those steps were already sent to the user\./);
});


for (const mode of ["summary", "raw"])
	test(`a ${mode} rewind to a fork's start keeps the fork's results and wake notes in place`, async () => {
		const entries = [
			entry("u0", { role: "user", content: "go" }),
			call("a1", ["c1", "fork", { name: "f1", task: "t" }]),
			result("r1", "c1", "fork", "started fork f1", { name: "f1" }),
			{ id: "w1", type: "custom_message", message: { role: "custom", customType: "pi-context-results", content: "fork f1 done ref:rc-1\nASK: which?" } },
			call("a2", ["c2", "read", { path: "x" }]),
			result("r2", "c2", "read", "file text"),
			call("a3", ["c3", "checkpoint", { action: "rewind", target: "fork:f1" }]),
			rewindResult("r3", "c3", "fork:f1", mode),
		];
		const { ext, ctx } = await load(entries);
		const out = await endTurn(ext, ctx, entries.at(-1), { messageEntryId: "a3", resultIds: ["r3"] });
		assert.deepEqual(nulled(out), ["a2", "r2", "a3", "r3"]);
	});

const sized = (tokens: number, toolName = "bash") => ({ toolName, input: {}, content: [{ type: "text", text: "x".repeat(tokens * BYTES_PER_TOKEN) }], isError: false });
const nudged = (out: any) => out?.content?.some((block: { text?: string }) => block.text?.startsWith("[checkpoint]")) ?? false;
const nudgeLine = (out: any) => out?.content?.find((block: { text?: string }) => block.text?.startsWith("[checkpoint]"))?.text;

/** A fake session that runs each batch of calls as pi does: every call's tool_result and tool_execution_end fire before the batch's result entries land with message_end. */
async function session(settings: object = { nudgeTokens: 1000 }, ctxOverrides: object = {}, entries: any[] = [entry("u0", { role: "user", content: "go" })]) {
	const ext = await loadExtension("checkpoint", { agentDir: forksAgentDir(settings), pi: { getSettings: () => ({}) } });
	const sessionManager = { getBranch: () => entries, getLeafId: () => entries.at(-1)?.id ?? null, buildSessionProjection: () => ({ entries: entries.map((e) => ({ sourceEntry: e, messages: e.message ? [e.message] : [] })) }) };
	const ctx = ext.makeCtx({ sessionManager: sessionManager as any, ...ctxOverrides });
	let count = entries.length;
	const batch = async (events: any[]) => {
		const ids = events.map(() => `c${++count}`);
		entries.push(call(`a${count}`, ...ids.map((id, i): [string, string, object] => [id, events[i].toolName, events[i].input ?? {}])));
		const outs = [];
		for (const [i, event] of events.entries()) {
			const out = await ext.fire("tool_result", { ...event, toolCallId: ids[i] }, ctx);
			outs.push(out);
			await ext.fire("tool_execution_end", { toolCallId: ids[i], toolName: event.toolName, result: { content: out?.content ?? event.content }, isError: false }, ctx);
		}
		for (const [i, event] of events.entries()) {
			const message = { role: "toolResult", toolCallId: ids[i], toolName: event.toolName, content: outs[i]?.content ?? event.content, details: event.details, isError: false };
			entries.push(entry(`r${ids[i]}`, message));
			await ext.fire("message_end", { message }, ctx);
		}
		return outs;
	};
	const step = async (event: any) => (await batch([event]))[0];
	const markStep = (name = "m1") => step({ ...sized(0, "checkpoint"), details: { action: "mark", name } });
	return { ext, ctx, entries, batch, step, markStep };
}

describe("checkpoint nudge", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_HERDSMAN_MAILBOX: undefined });

	test("nudges each time another threshold of context growth builds up since the last checkpoint, keeps the result, gives the advice only in the first nudge, and keeps counting across user messages", async () => {
		const s = await session();
		await s.ext.fire("agent_start");
		const outs = [];
		for (let i = 0; i < 4; i++) outs.push(await s.step(sized(250)));
		s.entries.push(entry("u1", { role: "user", content: "next" }));
		await s.ext.fire("agent_start");
		for (let i = 0; i < 4; i++) outs.push(await s.step(sized(250)));
		assert.deepEqual(outs.map(nudged), [false, false, false, true, false, false, false, true]);
		assert.equal(outs[3].content[0].text.length, 250 * BYTES_PER_TOKEN);
		assert.match(nudgeLine(outs[3]), /^\[checkpoint\] ~1K tokens of context since the last checkpoint\. If the work since then is finished, checkpoint rewind to its start \(`user`, `fork:<name>` or the call before it\), not just the last few calls/);
		assert.equal(nudgeLine(outs[7]), "[checkpoint] ~2K tokens of context since the last checkpoint.");

		await s.markStep();
		for (let i = 0; i < 3; i++) assert.equal(nudged(await s.step(sized(300))), false);
		assert.match(nudgeLine(await s.step(sized(200))), /~1K tokens.*If the work since then is finished/);
		s.entries.push({ id: "k1", type: "compaction" });
		assert.equal(nudged(await s.step(sized(900))), false, "a compaction starts a new count");
		assert.match(nudgeLine(await s.step(sized(200))), /~1K tokens.*If the work since then is finished/);
	});

	test("does not count reply text a fold keeps", async () => {
		const s = await session();
		await s.markStep();
		s.entries.push(entry("a-reply", { role: "assistant", content: [{ type: "text", text: "x".repeat(4000) }] }));
		assert.equal(nudged(await s.step(sized(500))), false);
	});

	test("counts a codemode script's call results until the script's own result lands, then only that result", async () => {
		const s = await session();
		await s.markStep();
		s.entries.push(call("a-cm", ["cm", "codemode", {}]));
		await s.ext.fire("tool_execution_end", { toolCallId: "n1", toolName: "read", parentToolCallId: "cm", result: sized(2000), isError: false }, s.ctx);
		const out = await s.ext.fire("tool_result", { ...sized(10, "codemode"), toolCallId: "cm" }, s.ctx);
		assert.match(nudgeLine(out), /~2K tokens/);
		const message = { role: "toolResult", toolCallId: "cm", toolName: "codemode", content: out.content, isError: false };
		s.entries.push(entry("r-cm", message));
		await s.ext.fire("message_end", { message }, s.ctx);
		assert.equal(nudged(await s.step(sized(1500))), false);
	});

	test("counts the earlier results of a parallel batch before they land", async () => {
		const s = await session();
		await s.markStep();
		assert.deepEqual((await s.batch([sized(400), sized(400), sized(400)])).map(nudged), [false, false, true]);
	});

	test("keeps the count from a checkpoint on the branch across a reload, and starts from the leaf without one", async () => {
		const s = await session();
		await s.markStep();
		for (let i = 0; i < 3; i++) await s.step(sized(300));
		const resumed = await session({ nudgeTokens: 1000 }, {}, s.entries);
		await resumed.ext.fire("session_start", { reason: "reload" }, resumed.ctx);
		assert.equal(nudged(await resumed.step(sized(200))), true);
		const fresh = await session({ nudgeTokens: 1000 }, {}, s.entries.filter((e) => e.message?.toolName !== "checkpoint"));
		await fresh.ext.fire("session_start", { reason: "resume" }, fresh.ctx);
		assert.equal(nudged(await fresh.step(sized(200))), false);
	});
});

const nudgedOnce = async () => {
	const s = await session();
	await s.ext.fire("agent_start");
	return nudged(await s.step(sized(1000)));
};

describe("checkpoint nudge in a delegate", () => {
	useEnv({ PI_CONTEXT_CHILD: "/handshake.json", PI_CONTEXT_CHECKPOINT_NUDGE: undefined });

	test("a delegate is nudged", async () => assert.equal(await nudgedOnce(), true));
});

describe("checkpoint nudge switched off", () => {
	useEnv({ PI_CONTEXT_CHILD: "/handshake.json", PI_CONTEXT_CHECKPOINT_NUDGE: "off" });

	test("PI_CONTEXT_CHECKPOINT_NUDGE=off stops a delegate's nudge", async () => assert.equal(await nudgedOnce(), false));
});

describe("checkpoint nudge switched off in the main session", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_CHECKPOINT_NUDGE: "off" });

	test("PI_CONTEXT_CHECKPOINT_NUDGE=off keeps the main session's nudge", async () => assert.equal(await nudgedOnce(), true));
});

const ceilingLine = (out: any) => out?.content?.some((block: { text?: string }) => block.text?.includes("compact_now")) ?? false;
async function ceilingRun(usages: number[]) {
	let tokens = 0;
	const s = await session({ ceilingTokens: 120_000 }, { getContextUsage: () => ({ tokens }) });
	const outs = [];
	for (const usage of usages) {
		tokens = usage;
		outs.push(ceilingLine(await s.step(sized(0))));
	}
	return outs;
}

describe("context ceiling nudge", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("fires once at the crossing and again only after usage drops below and crosses again", async () => {
		assert.deepEqual(await ceilingRun([100_000, 120_000, 130_000, 110_000, 125_000]), [false, true, false, false, true]);
	});

	async function ceilingTurns(turns: { tokens: number; tool?: string }[]) {
		let tokens = 0;
		const compacts: any[] = [];
		const s = await session({ ceilingTokens: 120_000 }, { getContextUsage: () => ({ tokens }), compact: (options: any) => (compacts.push(options), options.onComplete()) });
		const counts = [];
		const ended = [];
		for (const turn of turns) {
			tokens = turn.tokens;
			await s.step(sized(0, turn.tool));
			await s.ext.fire("turn_end", { toolResults: [{ toolName: turn.tool ?? "bash" }], toolResultEntryIds: [] }, s.ctx);
			counts.push(compacts.length);
			await s.ext.fire("agent_end", { messages: [] }, s.ctx);
			ended.push(compacts.length);
		}
		return { counts: ended, atTurnEnd: counts, sent: s.ext.pi.sentMessages.map((sent: any[]) => String(sent[0].content)) };
	}

	test("compacts at the end of the turn after the ceiling line, then continues with the user's unanswered message quoted", async () => {
		const { counts, sent } = await ceilingTurns([{ tokens: 100_000 }, { tokens: 130_000 }, { tokens: 135_000 }]);
		assert.deepEqual(counts, [0, 0, 1]);
		assert.match(sent.at(-1) ?? "", /^Compaction finished\..*Reply to it: "go"$/);
	});

	test("starts the compaction only once the agent is idle, so no model request is aborted", async () => {
		const { atTurnEnd, counts } = await ceilingTurns([{ tokens: 130_000 }, { tokens: 135_000 }]);
		assert.deepEqual(atTurnEnd, [0, 0]);
		assert.deepEqual(counts, [0, 1]);
	});

	test("does not compact when the context drops below the ceiling, or the turn called compact_now", async () => {
		assert.deepEqual((await ceilingTurns([{ tokens: 130_000 }, { tokens: 110_000 }])).counts, [0, 0]);
		assert.deepEqual((await ceilingTurns([{ tokens: 130_000 }, { tokens: 130_000, tool: "compact_now" }])).counts, [0, 0]);
	});

	test("does not compact while a queued compact_now compaction runs, as pi fails a compaction that overlaps another", async () => {
		let tokens = 0;
		const compacts: any[] = [];
		const s = await session({ ceilingTokens: 120_000 }, { getContextUsage: () => ({ tokens }), compact: (options: any) => compacts.push(options) });
		const compactNow = await loadExtension("compact-now");
		assert.equal((await compactNow.callTool("compact_now", { instructions: "summary" }, s.ctx)).isError, true, "refused for a missing reply, so it waits for agent_end");
		for (const turn of [130_000, 130_000]) {
			tokens = turn;
			await s.step(sized(0));
			await s.ext.fire("turn_end", { toolResults: [{ toolName: "bash" }], toolResultEntryIds: [] }, s.ctx);
		}
		await compactNow.fire("agent_end", { messages: [] }, s.ctx);
		await s.ext.fire("agent_end", { messages: [] }, s.ctx);
		compacts.forEach((options) => options.onComplete());
		assert.equal(compacts.length, 1);
	});
});

describe("context ceiling nudge in a delegate", () => {
	useEnv({ PI_CONTEXT_CHILD: "/handshake.json", PI_CONTEXT_CHECKPOINT_NUDGE: undefined });

	test("never fires", async () => assert.deepEqual(await ceilingRun([130_000]), [false]));

	test("never compacts", async () => {
		const compacts: unknown[] = [];
		const s = await session({ ceilingTokens: 120_000 }, { getContextUsage: () => ({ tokens: 130_000 }), compact: (options: unknown) => compacts.push(options) });
		for (let turn = 0; turn < 2; turn++) {
			await s.step(sized(0));
			await s.ext.fire("turn_end", { toolResults: [{ toolName: "bash" }], toolResultEntryIds: [] }, s.ctx);
		}
		assert.equal(compacts.length, 0);
	});
});

describe("checkpoint rewind nudge", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_HERDSMAN_MAILBOX: undefined, PI_CACHE_RETENTION: undefined, AWS_BEDROCK_FORCE_CACHE: undefined });

	/** Per-million-token prices: carrying 1000 tokens through 20 requests costs 6 cents more than reading them once, so a 1000-token summary needs a run of about 4125 tokens. */
	const model = { api: "anthropic-messages", cost: { input: 3, output: 15, cacheRead: 0.3, cacheWrite: 3.75 } };
	/** A provider with no cache-write price bills the summary as fresh input: a 1000-token summary needs a run of about 3500 tokens, with or without long retention. */
	const openai = { api: "openai-responses", cost: { input: 2.5, output: 10, cacheRead: 0.25, cacheWrite: 0 } };

	async function run(batches: number[], tokens: number, opening: "mark" | "call" | "none" = "mark", activeModel: object = model, providerEnv?: Record<string, string>, settings: object = { ceilingTokens: 120_000 }) {
		const s = await session(settings, { model: activeModel as any, modelRegistry: { getApiKeyAndHeaders: async () => ({ ok: true, env: providerEnv }) } as any });
		await s.ext.fire("agent_start");
		if (opening === "mark") await s.markStep();
		if (opening === "call") await s.step(sized(1, "read"));
		const outs = [];
		for (const size of batches) outs.push(...(await s.batch(Array.from({ length: size }, () => sized(tokens)))));
		return { ...s, outs };
	}
	const rewindLines = (outs: any[]) => outs.map((out) => out?.content?.map((block: { text: string }) => block.text).find((text: string) => text.startsWith("[checkpoint] rewind")));
	const fired = (outs: any[]) => rewindLines(outs).filter(Boolean);

	test("suggests the latest mark once a run's tokens cost more to carry than to fold, summary reads included", async () => {
		const lines = rewindLines((await run([1, 1, 1, 1, 1, 1], 1000)).outs);
		assert.deepEqual(lines.map(Boolean), [false, false, false, false, true, false]);
		assert.match(lines[4], /^\[checkpoint\] rewind to "m1": 5 calls, ~5K tokens/);
	});

	test("stays quiet when the run costs less to carry than to fold, or is short", async () => {
		assert.deepEqual(fired((await run([1, 1, 1, 1, 1], 700)).outs), []);
		assert.deepEqual(fired((await run([1, 1, 1, 1], 5000)).outs), []);
	});

	test("counts the messages a rewind keeps after the target as written to the cache again", async () => {
		const s = await session({ ceilingTokens: 120_000 }, { model: model as any, modelRegistry: { getApiKeyAndHeaders: async () => ({ ok: true }) } as any });
		await s.ext.fire("agent_start");
		await s.markStep();
		s.entries.push({ id: "w1", type: "custom_message", message: { role: "custom", customType: "pi-context-results", content: "x".repeat(20_000 * BYTES_PER_TOKEN) } });
		const outs = [];
		for (let i = 0; i < 20; i++) outs.push(await s.step(sized(1000)));
		const lines = rewindLines(outs);
		assert.deepEqual(lines.slice(0, 6).filter(Boolean), [], "a short run does not pay for writing the kept fork result again");
		assert.ok(lines.some(Boolean), "a long enough run still pays");
	});

	test("stays quiet without the model's prices", async () => {
		const s = await session({ ceilingTokens: 120_000 });
		await s.markStep();
		for (let i = 0; i < 6; i++) assert.deepEqual(fired([await s.step(sized(5000))]), []);
	});

	test("the ceiling nudge waits for the next result when the rewind nudge fires", async () => {
		let tokens = 0;
		const s = await session({ ceilingTokens: 120_000 }, { model: model as any, getContextUsage: () => ({ tokens }) });
		await s.markStep();
		const outs = [];
		for (let i = 0; i < 6; i++) {
			tokens = i < 4 ? 0 : 200_000;
			outs.push(await s.step(sized(1000)));
		}
		assert.deepEqual(rewindLines(outs).map(Boolean), [false, false, false, false, true, false]);
		assert.deepEqual(outs.map(ceilingLine), [false, false, false, false, false, true]);
	});

	test("names the call before the run when no mark opened it", async () => {
		const { outs, ext, ctx, step } = await run([1, 1, 1, 1, 1], 1000, "call");
		assert.match(fired(outs)[0], /^\[checkpoint\] rewind to "call:c2": 5 calls/);
		await step(sized(1000));
		await step(sized(1000));
		const rewound = await ext.tools.checkpoint.execute("cx", { action: "rewind", target: "call:c2", summary: "S" }, undefined, undefined, ctx);
		assert.equal(rewound.details.target, "call:c2");
	});

	test("prices only the calls after the rewind boundary, not the first batch that a rewind to its call keeps", async () => {
		assert.deepEqual(fired((await run([3, 1, 1, 1], 1000, "none")).outs), []);
		assert.match(fired((await run([3, 1, 1, 1, 1, 1], 1000, "none")).outs)[0], /^\[checkpoint\] rewind to "call:c2": 5 calls/);
	});

	test("resolves the target by call id when the nudge fires in the middle of a parallel batch", async () => {
		assert.match(fired((await run([1, 1, 1, 3, 1], 1000, "call")).outs)[0], /^\[checkpoint\] rewind to "call:c2": 6 calls/, "the batch's calls whose results have not landed are removed too");
	});

	test("prices cache writes at the one hour rate when that retention is in use", async () => {
		process.env.PI_CACHE_RETENTION = "long";
		assert.deepEqual(fired((await run([1, 1, 1, 1, 1], 860)).outs), []);
		delete process.env.PI_CACHE_RETENTION;
		assert.equal(fired((await run([1, 1, 1, 1, 1], 860)).outs).length, 1);
	});

	test("bills a provider without a cache-write price as fresh input, whatever the retention", async () => {
		assert.deepEqual(fired((await run([1, 1, 1, 1, 1], 650, "mark", openai)).outs), []);
		process.env.PI_CACHE_RETENTION = "long";
		assert.equal(fired((await run([1, 1, 1, 1, 1], 750, "mark", openai)).outs).length, 1);
	});

	test("uses the one hour write rate on Bedrock only for the models pi gives cache points", async () => {
		process.env.PI_CACHE_RETENTION = "long";
		const bedrock = (id: string) => ({ ...model, api: "bedrock-converse-stream", id, name: id });
		assert.equal(fired((await run([1, 1, 1, 1, 1], 860, "mark", bedrock("amazon.nova-pro-v1:0"))).outs).length, 1);
		assert.deepEqual(fired((await run([1, 1, 1, 1, 1], 860, "mark", bedrock("anthropic.claude-sonnet-4-5-20250929-v1:0"))).outs), []);
	});

	test("uses the one hour write rate on a Bedrock model with no Claude name when AWS_BEDROCK_FORCE_CACHE is 1, as pi gives it cache points", async () => {
		process.env.PI_CACHE_RETENTION = "long";
		const profile = { ...model, api: "bedrock-converse-stream", id: "arn:aws:bedrock:us-east-1:<account-id>:application-inference-profile/abc", name: "team profile" };
		const claude3 = { ...profile, id: "anthropic.claude-3-opus-20240229-v1:0", name: "anthropic.claude-3-opus-20240229-v1:0" };
		assert.equal(fired((await run([1, 1, 1, 1, 1], 860, "mark", profile)).outs).length, 1);
		process.env.AWS_BEDROCK_FORCE_CACHE = "1";
		assert.deepEqual(fired((await run([1, 1, 1, 1, 1], 860, "mark", profile)).outs), []);
		assert.equal(fired((await run([1, 1, 1, 1, 1], 860, "mark", claude3)).outs).length, 1);
	});

	test("reads AWS_BEDROCK_FORCE_CACHE from the provider's env before the process env", async () => {
		process.env.PI_CACHE_RETENTION = "long";
		const profile = { ...model, api: "bedrock-converse-stream", id: "arn:aws:bedrock:us-east-1:<account-id>:application-inference-profile/abc", name: "team profile" };
		const nudges = async (providerEnv: Record<string, string>) => fired((await run([1, 1, 1, 1, 1], 860, "mark", profile, providerEnv)).outs).length;
		assert.equal(await nudges({ AWS_BEDROCK_FORCE_CACHE: "1" }), 0);
		process.env.AWS_BEDROCK_FORCE_CACHE = "1";
		assert.equal(await nudges({ AWS_BEDROCK_FORCE_CACHE: "0" }), 1);
		assert.equal(await nudges({}), 0);
	});

	test("fires again only after another threshold of growth", async () => {
		const { outs } = await run(Array(12).fill(1), 1000, "mark", model, undefined, { ceilingTokens: 120_000, nudgeTokens: 5000 });
		assert.deepEqual(rewindLines(outs).map(Boolean), [false, false, false, false, true, false, false, false, false, true, false, false]);
	});
});

test("loading reads no settings, because pi refuses action calls during load", async () => {
	const getSettings = () => {
		throw new Error("Extension runtime not initialized");
	};
	await loadExtension("checkpoint", { agentDir: forksAgentDir(), pi: { getSettings } });
});

describe("renderFold", () => {
	initTheme();
	const theme = { fg: (_color: string, text: string) => text, bg: (_color: string, text: string) => text } as any;
	const options = (expanded: boolean) => ({ expanded, outputPad: 0, keyHint: (_key: string, text: string) => `ctrl+o ${text}`, keyText: () => "ctrl+o" }) as any;
	const message = { role: "custom", customType: "checkpoint-fold", content: '[checkpoint summary to "a"] The steps since mark "a" were run.\nLong outcome\nmore', display: true, timestamp: 1 } as any;

	test("collapsed, a fold is one row naming its mode and target with the expand hint", () => {
		assert.deepEqual(renderFold(message, options(false), theme)?.render(80).map((line) => line.trimEnd()), ['checkpoint summary to "a" (ctrl+o to expand)']);
	});

	test("a click opens a collapsed fold to its full text, and a second click closes it", () => {
		const msg = { ...message };
		const shown = () => renderFold(msg, options(false), theme)!.render(80).map((line) => line.trimEnd());
		const click = () => renderFold(msg, options(false), theme)!.handleMouse!({ type: "click", button: "left", x: 0, y: 0, width: 40, height: 1 } as any);
		assert.deepEqual(click(), { handled: true });
		assert.ok(shown().some((line) => line.includes("Long outcome")));
		click();
		assert.deepEqual(shown(), ['checkpoint summary to "a" (ctrl+o to expand)']);
	});

	test("expanded, a fold falls back to pi's full-text view", () => {
		assert.equal(renderFold(message, options(true), theme), undefined);
	});
});
