import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, test } from "vitest";
import { CONTINUE_MESSAGE as CD_CONTINUE } from "../../src/llm_prompts/prompts/pi/extensions/llm-prompts/cd.ts";
import { COMPACT_FAILED, continueMessage } from "../../src/llm_prompts/prompts/pi/extensions/compact-now.ts";
import { CONTINUE_MESSAGE as RELOAD_CONTINUE } from "../../src/llm_prompts/prompts/pi/extensions/llm-prompts/reload-now.ts";
import { CONTINUE_MESSAGE as RESTART_CONTINUE } from "../../src/llm_prompts/prompts/pi/extensions/llm-prompts/restart.ts";
import { forksAgentDir, loadExtension, tempDir, useEnv } from "./helpers.ts";

const entry = (id: string, type = "message", role = "user") => ({ id, type, message: { role } });
const turnEnd = { toolResults: [{ toolName: "compact_now" }], toolResultEntryIds: ["result"] };

const compactRequest = async (instructions = "summary") => {
	const compacts: { customInstructions: string }[] = [];
	const ext = await loadExtension("compact-now", {
		ctx: { compact: (options: any) => (compacts.push(options), options.onComplete()) },
	});
	await ext.callTool("compact_now", { instructions });
	return { ext, compacts };
};

const beforeCompact = (ext: any, branchEntries: any[], firstKeptEntryId: string) =>
	ext.fire("session_before_compact", {
		customInstructions: "summary",
		branchEntries,
		preparation: { firstKeptEntryId, tokensBefore: 7 },
	});

useEnv({ PI_CONTEXT_CHILD: "" });

const continueText = (ext: any) => String(ext.pi.sentMessages[0][0].content);

describe("compact_now", () => {
	test("sends the continue message hidden from the user", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.deepEqual(ext.pi.sent, []);
		assert.deepEqual(ext.pi.sentMessages[0], [{ customType: "session-continue", content: continueText(ext), display: false }, { deliverAs: "followUp", triggerTurn: true }]);
	});

	test("tells the main session to end the turn with no reply text when nothing is open", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.match(continueText(ext), /If nothing is open, end the turn with no reply text\.$/);
	});

	test("has the summary name each task's memory project and the session re-read the task there", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.match(continueText(ext), /re-read each in-progress memory `task\/` entity the summary names, in the memory project the summary names for it\./);
		assert.match(ext.tools.compact_now.parameters.properties.instructions.description, /each memory entity it names \(an in-progress `task\/`, or any other entity a later step writes\) with the project of its last memory read or write/);
	});

	test("tells a delegate to reply to its lead in its required format instead of an emoji", async () => {
		process.env.PI_CONTEXT_CHILD = "/tmp/handshake.json";
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.match(continueText(ext), /If nothing is open, reply to your lead in your required format\.$/);
		assert.doesNotMatch(continueText(ext), /emoji/);
	});

	test("compacts at the end of the turn that called it, then continues", async () => {
		const { ext, compacts } = await compactRequest();
		assert.equal(compacts.length, 0);
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.deepEqual(compacts.map((options) => options.customInstructions), ["summary"]);
		assert.equal(ext.pi.sentMessages.length, 1);
	});

	test("compacts before any queued follow-up runs, without waiting for the settle", async () => {
		const { ext, compacts } = await compactRequest();
		ext.pi.sendUserMessage("fork result", { deliverAs: "followUp" });
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.equal(compacts.length, 1);
		assert.deepEqual(ext.pi.sent[0], ["fork result", { deliverAs: "followUp" }]);
		assert.equal(ext.pi.sent.length + ext.pi.sentMessages.length, 2);
	});

	for (const outcome of ["onComplete", "onError"] as const) {
		test(`does not touch the stale context when ${outcome} runs after a reload`, async () => {
			let options: any;
			const ext = await loadExtension("compact-now", { ctx: { compact: (given: any) => void (options = given) } });
			await ext.callTool("compact_now", { instructions: "summary" });
			await ext.fire("turn_end", turnEnd);
			await ext.fire("agent_end", { messages: [] });
			await ext.fire("session_shutdown", { reason: "reload" });
			const stale = () => {
				throw new Error("This extension ctx is stale after session replacement or reload.");
			};
			Object.defineProperty(ext.ctx, "hasUI", { get: stale });
			ext.pi.sendUserMessage = stale;
			assert.doesNotThrow(() => options[outcome](new Error("Operation aborted")));
		});
	}

	test("lists the reloads, restarts and directory changes already done, so the session does not redo them", async () => {
		const said = (text: string, timestamp: string) => ({ type: "message", timestamp, message: { role: "user", content: text } });
		const hidden = (text: string, timestamp: string) => ({ type: "custom_message", customType: "session-continue", timestamp, content: text });
		const branch = [said(RELOAD_CONTINUE, "2026-12-10T11:00:00Z"), hidden(RELOAD_CONTINUE, "2026-12-10T12:05:00Z"), said(RESTART_CONTINUE, "2026-12-10T12:07:00Z"), hidden(CD_CONTINUE, "2026-12-10T12:09:00Z")];
		const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch }, compact: (options: any) => options.onComplete() } });
		await ext.callTool("compact_now", { instructions: "summary" });
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.match(continueText(ext), / Already done: reload at 12:05 UTC, restart at 12:07 UTC, directory change at 12:09 UTC\. Do not run them again for the changes before them\.$/);
		assert.match(ext.tools.compact_now.parameters.properties.instructions.description, /each action it names marked done with its time, or pending/);
	});

	test("ignores a turn that did not call it", async () => {
		const { ext, compacts } = await compactRequest();
		await ext.fire("turn_end", { toolResults: [{ toolName: "bash" }], toolResultEntryIds: ["other"] });
		assert.equal(compacts.length, 0);
	});

	test("keeps the entries after the tool result in context", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const branch = [entry("old"), entry("call", "message", "assistant"), entry("result", "message", "toolResult"), entry("late"), entry("later")];
		const result = await beforeCompact(ext, branch, "old");
		assert.equal(result.compaction.firstKeptEntryId, "late");
		assert.equal(result.compaction.summary, "summary");
	});

	test("appends the user and assistant text since the last compaction to the summary, without tool output", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const msg = (id: string, role: string, content: unknown) => ({ id, type: "message", message: { role, content } });
		const branch = [
			msg("before", "user", "hidden by an older compaction"),
			{ id: "c", type: "compaction" },
			msg("u1", "user", "please fix the bug"),
			msg("a1", "assistant", [{ type: "text", text: "on it" }, { type: "toolCall", name: "bash" }]),
			msg("t1", "toolResult", "SECRET TOOL OUTPUT"),
			entry("result", "message", "toolResult"),
			entry("kept"),
		];
		const result = await beforeCompact(ext, branch, "kept");
		assert.equal(result.compaction.summary, "summary\n\n## Earlier chat (text only)\n\nuser: please fix the bug\n\nassistant: on it");
	});

	test("drops the oldest text first once the digest passes 4000 tokens", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const msg = (id: string, text: string) => ({ id, type: "message", message: { role: "user", content: text } });
		const branch = [msg("old", "o".repeat(9000)), msg("new", "n".repeat(9000)), entry("result", "message", "toolResult"), entry("kept")];
		const { summary } = (await beforeCompact(ext, branch, "kept")).compaction;
		assert.ok(summary.includes("n".repeat(9000)));
		assert.ok(summary.includes("oooo") && !summary.includes("o".repeat(2000)));
	});

	test("keeps every entry that arrived after the call when compaction runs much later", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const late = Array.from({ length: 50 }, (_, index) => entry(`late-${index}`));
		const branch = [entry("old"), entry("result", "message", "toolResult"), ...late];
		const result = await beforeCompact(ext, branch, "old");
		assert.equal(result.compaction.firstKeptEntryId, "late-0");
	});

	test("keeps the default cut when the tool result is not on the branch", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const result = await beforeCompact(ext, [entry("old"), entry("other")], "other");
		assert.equal(result.compaction.firstKeptEntryId, "other");
	});

	test("keeps the default cut when nothing follows the tool result", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const branch = [entry("old"), entry("result", "message", "toolResult")];
		const result = await beforeCompact(ext, branch, "old");
		assert.equal(result.compaction.firstKeptEntryId, "old");
	});

	test("keeps the default cut when the next entry is a tool result", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const branch = [entry("old"), entry("result", "message", "toolResult"), entry("sibling", "message", "toolResult")];
		const result = await beforeCompact(ext, branch, "old");
		assert.equal(result.compaction.firstKeptEntryId, "old");
	});

	test("keeps the default cut when it is later than the entry after the result", async () => {
		const { ext } = await compactRequest();
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		const branch = [entry("old"), entry("result", "message", "toolResult"), entry("late"), entry("later")];
		const result = await beforeCompact(ext, branch, "later");
		assert.equal(result.compaction.firstKeptEntryId, "later");
	});

	const said = (text: string, tool = true) => ({ type: "message", message: { role: "assistant", content: [...(text ? [{ type: "text", text }] : []), ...(tool ? [{ type: "toolCall", name: "compact_now" }] : [])] } });
	const user = { type: "message", message: { role: "user", content: "why?" } };
	const custom = (customType: string) => ({ type: "custom_message", customType });
	const refused = async (branch: unknown[]) => {
		const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch } } });
		const result = await ext.callTool("compact_now", { instructions: "summary" });
		return result.terminate !== true && result.isError === true && /write your reply/.test(result.content[0].text);
	};

	test("refuses until the turn has reply text for the user's last message, unless a non-user message started the turn", async () => {
		assert.equal(await refused([user, said("")]), true);
		assert.equal(await refused([user, said("  ", false), said("")]), true);
		assert.equal(await refused([said("old answer", false), user, said("")]), true);
		assert.equal(await refused([user, said("Because X.", false), said("")]), false);
		assert.equal(await refused([user, said("Because X.")]), false);
		assert.equal(await refused([user, said("", false), custom("fork"), said("")]), false);
		assert.equal(await refused([said("done", false), custom("fork"), custom("no-yap"), said("")]), false);
	});

	test("still refuses when the user's turn carries custom messages sent with it or steered in mid-turn", async () => {
		assert.equal(await refused([user, custom("fork"), custom("cache-miss-notice"), said("")]), true);
		const toolResult = { type: "message", message: { role: "toolResult", content: [] } };
		assert.equal(await refused([user, said(""), toolResult, custom("load-when"), said("")]), true);
	});

	const note = (text: string) => ({ type: "message", message: { role: "toolResult", content: [{ type: "text", text: "ok" }, { type: "text", text }] } });

	test("lets a compaction note after the user's last message lift the refusal, but not a result that only mentions compact_now", async () => {
		assert.equal(await refused([user, said(""), note("[pace] Context 107K. Rewind finished detours now, or compact_now at the next task boundary."), said("")]), false);
		assert.equal(await refused([user, said(""), custom("stale-extensions"), said("")]), true);
		assert.equal(await refused([note("[pace] compact_now now."), said("", false), user, said("")]), true);
		assert.equal(await refused([user, said(""), note("src/compact-now.ts:26: compact_now refuses [x] compact_now"), said("")]), true);
	});

	test("has the continue message quote the user's message that a compaction note let go unanswered", async () => {
		const branch = [user, said(""), note("[checkpoint] The context is past its ceiling. compact_now at the next task boundary."), said("")];
		const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch }, compact: (options: any) => options.onComplete() } });
		await ext.callTool("compact_now", { instructions: "summary" });
		await ext.fire("turn_end", turnEnd);
		await ext.fire("agent_end", { messages: [] });
		assert.match(continueText(ext), /The user's last message has no reply yet\. Reply to it: "why\?"$/);
		assert.equal(await refused([{ type: "message", message: { role: "user", content: continueText(ext) } }, said("")]), true);
	});

	test("compacts past the context ceiling without reply text, and the continue message quotes the user's message", async () => {
		const run = async (tokens: number) => {
			const ext = await loadExtension("compact-now", {
				agentDir: forksAgentDir({ ceilingTokens: 120_000 }),
				ctx: { sessionManager: { getBranch: () => [user, said("")] }, getContextUsage: () => ({ tokens }), compact: (options: any) => options.onComplete() },
			});
			const result = await ext.callTool("compact_now", { instructions: "summary" });
			await ext.fire("turn_end", turnEnd);
			await ext.fire("agent_end", { messages: [] });
			return { terminated: result.terminate === true, text: ext.pi.sentMessages[0] ? continueText(ext) : "" };
		};
		assert.equal((await run(110_000)).terminated, false);
		const over = await run(120_000);
		assert.equal(over.terminated, true);
		assert.match(over.text, /The user's last message has no reply yet\. Reply to it: "why\?"$/);
	});

	test("treats the continue messages that extensions send as the user as non-user turn starts", async () => {
		const sent = (content: string) => ({ type: "message", message: { role: "user", content: [{ type: "text", text: content }] } });
		for (const text of [continueMessage(), continueMessage(undefined, ["reload at 12:00 UTC"]), `${COMPACT_FAILED}timeout. Continue the task.`, RELOAD_CONTINUE, CD_CONTINUE, RESTART_CONTINUE])
			assert.equal(await refused([sent(text), said("")]), false, text);
		for (const text of [continueMessage(), RELOAD_CONTINUE, CD_CONTINUE])
			assert.equal(await refused([user, said("done."), { type: "custom_message", customType: "session-continue", content: text }, said("")]), false, text);
	});

	const deferred = async (refusedBranch: unknown[], endBranch: unknown[], endMessages: unknown[] = []) => {
		const compacts: { customInstructions: string }[] = [];
		let branch = refusedBranch;
		const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch }, compact: (options: any) => (compacts.push(options), options.onComplete()) } });
		const result = await ext.callTool("compact_now", { instructions: "later summary" });
		branch = endBranch;
		await ext.fire("agent_end", { messages: endMessages });
		await ext.fire("agent_end", { messages: endMessages });
		return { ext, result, compacts };
	};

	test("runs a compaction refused for a missing reply once the run ends with reply text", async () => {
		const { ext, result, compacts } = await deferred([user, said("")], [user, said("Because X.", false)]);
		assert.match(result.content[0].text, /queued/);
		assert.deepEqual(compacts.map((options) => options.customInstructions), ["later summary"]);
		assert.match(continueText(ext), /^Compaction finished\./);
		assert.doesNotMatch(continueText(ext), /no reply yet/);
	});

	test("runs a queued compaction when the run ends with no reply text, without asking for a reply", async () => {
		const { ext, compacts } = await deferred([user, said("")], [user, said("", false)]);
		assert.deepEqual(compacts.map((options) => options.customInstructions), ["later summary"]);
		assert.doesNotMatch(continueText(ext), /no reply yet/);
	});

	test("drops a queued compaction when the run ends aborted or errored", async () => {
		for (const stopReason of ["aborted", "error"]) {
			const { compacts } = await deferred([user, said("")], [user, said("", false)], [{ role: "assistant", stopReason }]);
			assert.deepEqual(compacts, [], stopReason);
		}
	});

	test("drops a queued compaction when a later compact_now call goes through", async () => {
		const compacts: unknown[] = [];
		let branch = [user, said("")];
		const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch }, compact: (options: unknown) => compacts.push(options) } });
		await ext.callTool("compact_now", { instructions: "first" });
		branch = [user, said("Because X.", false), said("")];
		await ext.callTool("compact_now", { instructions: "second" });
		await ext.fire("agent_end", { messages: [] });
		assert.deepEqual(compacts, []);
	});

	test("drops a queued compaction once another compaction starts", async () => {
		const compacts: unknown[] = [];
		const branch = [user, said("")];
		const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch }, compact: (options: unknown) => compacts.push(options) } });
		await ext.callTool("compact_now", { instructions: "queued" });
		await beforeCompact(ext, branch, "x");
		await ext.fire("session_compact", { compactionEntry: { summary: "s", firstKeptEntryId: "x" } });
		await ext.fire("agent_end", { messages: [] });
		assert.deepEqual(compacts, []);
	});

	test("starts no second compaction while one runs", async () => {
		const compacts: unknown[] = [];
		const ext = await loadExtension("compact-now", { ctx: { compact: (options: unknown) => compacts.push(options) } });
		for (const instructions of ["first", "second"]) {
			await ext.callTool("compact_now", { instructions });
			await ext.fire("turn_end", turnEnd);
			await ext.fire("agent_end", { messages: [] });
		}
		assert.equal(compacts.length, 1);
	});

	test("lets a delegate compact without reply text, since it answers through reply", async () => {
		process.env.PI_CONTEXT_CHILD = "1";
		try {
			assert.equal(await refused([user, said("")]), false);
		} finally {
			process.env.PI_CONTEXT_CHILD = "";
		}
	});
});

const HOUR = 3_600_000;
const now = Date.now();
const stamped = (type: string, at = now) => ({ type, timestamp: new Date(at).toISOString(), message: { role: "assistant", content: [] } });
const turns = (count: number, at = now) => Array.from({ length: count }, () => stamped("message", at));

const DEFAULT_TOKENS = 300_000;

async function rotationNudges(branches: object[][], tokens = 0, contextWindow?: number, compactTokens = 1000) {
	const agentDir = tempDir("compact-now-agent");
	fs.mkdirSync(path.join(agentDir, "pi-context"));
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ compactTurns: 3, compactMinutes: 120, compactTokens }));
	const ext = await loadExtension("compact-now", { agentDir });
	let branch: object[] = [];
	const ctx = ext.makeCtx({ sessionManager: { getBranch: () => branch } as any, getContextUsage: () => ({ tokens, contextWindow }) } as any);
	const outs = [];
	for (const next of branches) {
		branch = next;
		const out: any = await ext.fire("tool_result", { toolName: "bash", content: [{ type: "text", text: "ok" }] }, ctx);
		outs.push(out?.content?.some((block: { text?: string }) => block.text?.includes("compact_now")) ?? false);
	}
	return outs;
}

describe("long session nudge", () => {
	const noted = [...turns(3), { type: "message", timestamp: new Date(now).toISOString(), message: { role: "toolResult", content: [{ type: "text", text: "[session] This session has run 3 turns. compact_now" }] } }, ...turns(1)];
	const compacted = (after: number) => [...noted, stamped("compaction"), ...turns(after)];

	test("fires once past the turn limit and again only after a compaction", async () => {
		assert.deepEqual(await rotationNudges([turns(2), turns(3), noted, compacted(1), compacted(3)]), [false, true, false, false, true]);
	});

	test("fires past the time limit", async () => {
		assert.deepEqual(await rotationNudges([[stamped("message", now - HOUR)], [stamped("message", now - 3 * HOUR)]]), [false, true]);
	});

	test("fires past the context token limit", async () => {
		assert.deepEqual(await rotationNudges([turns(1)], 1000), [true]);
	});

	test("fires at 3/4 of a context window smaller than the token limit", async () => {
		assert.deepEqual(await rotationNudges([turns(1)], 149_999, 200_000, DEFAULT_TOKENS), [false]);
		assert.deepEqual(await rotationNudges([turns(1)], 150_000, 200_000, DEFAULT_TOKENS), [true]);
	});

	test("keeps the token limit on a large context window", async () => {
		assert.deepEqual(await rotationNudges([turns(1)], 299_999, 1_000_000, DEFAULT_TOKENS), [false]);
		assert.deepEqual(await rotationNudges([turns(1)], DEFAULT_TOKENS, 1_000_000, DEFAULT_TOKENS), [true]);
	});

	test("never fires in a delegate", async () => {
		process.env.PI_CONTEXT_CHILD = "/handshake.json";
		try {
			assert.deepEqual(await rotationNudges([turns(5)]), [false]);
		} finally {
			process.env.PI_CONTEXT_CHILD = "";
		}
	});
});

describe("compact_now scope inherited", () => {
	const entries = [{ id: "a" }, { id: "b" }, { id: "c" }, { id: "d" }].map((entry) => ({ ...entry, type: "message", message: { role: "user" } }));
	const warmFork = (inherited: string | null) => {
		const dir = fs.mkdtempSync(path.join(os.tmpdir(), "inherited-"));
		const handshake = path.join(dir, "handshake.json");
		fs.writeFileSync(handshake, JSON.stringify({ role: "writer", inherited, readMcp: [] }));
		process.env.PI_CONTEXT_CHILD = handshake;
		process.env.PI_CONTEXT_FORK_MODE = "warm";
	};
	useEnv({ PI_CONTEXT_FORK_MODE: "" });

	test("is refused outside a warm fork", async () => {
		const ext = await loadExtension("compact-now", { ctx: {} });
		const result = await ext.callTool("compact_now", { instructions: "s", scope: "inherited" });
		assert.equal(result.isError, true);
		assert.match(result.content[0].text, /only in a warm fork/);
	});

	test("keeps the entries after the inherited one", async () => {
		warmFork("b");
		const again = await loadExtension("compact-now", { ctx: { compact: (options: any) => options.onComplete() } });
		await again.callTool("compact_now", { instructions: "summary", scope: "inherited" });
		await again.fire("turn_end", turnEnd);
		await again.fire("agent_end", { messages: [] });
		const result = await beforeCompact(again, entries, "d");
		assert.equal(result.compaction.firstKeptEntryId, "c");
	});

	test("keeps every entry when nothing was inherited", async () => {
		warmFork(null);
		const again = await loadExtension("compact-now", { ctx: { compact: (options: any) => options.onComplete() } });
		await again.callTool("compact_now", { instructions: "summary", scope: "inherited" });
		await again.fire("turn_end", turnEnd);
		await again.fire("agent_end", { messages: [] });
		const result = await beforeCompact(again, entries, "d");
		assert.equal(result.compaction.firstKeptEntryId, "a");
	});
});
