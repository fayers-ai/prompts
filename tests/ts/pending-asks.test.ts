import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { initTheme } from "@earendil-works/pi-coding-agent";
import { forksAgentDir, loadExtension, makeEvents, renderWidget, tempDir } from "./helpers.ts";
import { load as loadWork } from "./work/helpers.ts";

async function load(pi?: object, forks?: object) {
	const ext = await loadExtension("pending-asks", { pi, agentDir: forks ? forksAgentDir(forks) : undefined });
	const widgets: [string, unknown][] = [];
	const entries = () => ext.pi.appended.map(([customType, data]) => ({ type: "custom", customType, data }));
	const ctx = ext.makeCtx({
		ui: { notify: (message: string, level?: string) => ctx.notices.push([message, level]), setWidget: (key: string, content?: unknown) => widgets.push([key, content]) },
		sessionManager: { getBranch: entries } as any,
	});
	return { ext, ctx, widgets, lastWidget: (width?: number) => renderWidget(widgets.at(-1)?.[1], width) };
}

const options = [{ title: "Nova", description: "short and bright" }, { title: "Vega" }];
const openIds = (ext: Awaited<ReturnType<typeof load>>["ext"]) => ext.module.openAsks(ext.pi.appended.map(([customType, data]) => ({ type: "custom", customType, data }))).map((ask: any) => ask.id);

describe("pending asks", () => {
	test("an add past the pending cap points at the park-and-notify fallback", async () => {
		const { ext, ctx } = await load();
		for (let n = 0; n < 10; n++) await ext.callTool("asks", { action: "add", text: `q${n}`, options }, ctx);
		await assert.rejects(ext.callTool("asks", { action: "add", text: "plain", options }, ctx), (error: Error) => /park/.test(error.message) && /notification/.test(error.message) && !/decide it yourself/.test(error.message));
	});

	test("an add past the pending cap is refused with a hold message", async () => {
		const { ext, ctx } = await load();
		for (let n = 0; n < 10; n++) await ext.callTool("asks", { action: "add", text: `q${n}`, options }, ctx);
		await assert.rejects(ext.callTool("asks", { action: "add", text: "one too many", options }, ctx), /10 asks already wait.*Hold this ask/);
		await ext.callTool("asks", { action: "resolve", id: "a1" }, ctx);
		assert.match((await ext.callTool("asks", { action: "add", text: "fits now", options }, ctx)).content[0].text, /pinned/);
	});

	test("add then resolve folds the queue and updates the widget", async () => {
		const { ext, ctx, lastWidget } = await load();
		assert.match((await ext.callTool("asks", { action: "add", text: "pick a name", options }, ctx)).content[0].text, /a1 pinned/);
		await ext.callTool("asks", { action: "add", text: "ok to push?", options }, ctx);
		assert.deepEqual(ext.module.openAsks(ext.pi.appended.map(([customType, data]) => ({ type: "custom", customType, data }))).map((ask: any) => ask.id), ["a1", "a2"]);
		assert.match(lastWidget()!.join("\n"), /a1.*pick a name[\s\S]*a2.*ok to push/);
		assert.match((await ext.callTool("asks", { action: "resolve", id: "a1" }, ctx)).content[0].text, /a1 resolved/);
		assert.doesNotMatch(lastWidget()!.join("\n"), /pick a name/);
		await ext.callTool("asks", { action: "add", text: "third", options }, ctx);
		assert.match(lastWidget()!.join("\n"), /a3.*third/);
	});

	test("open asks stay the widget nearest the editor after a tool result or a Work widget refresh", async () => {
		const events = makeEvents();
		const { ext, ctx, widgets } = await load({ events });
		const work = await loadWork(2, tempDir("work-agent"), { events });
		await ext.callTool("asks", { action: "add", text: "pick a name", options }, ctx);
		await ext.fire("tool_result", { toolCallId: "c1", toolName: "codemode", content: [], isError: false }, ctx);
		assert.equal(widgets.at(-1)?.[0], "pending-asks");
		const before = widgets.length;
		await work.work({ action: "add", key: "k1", text: "a task" });
		assert.ok(work.widgets.length > 0);
		assert.equal(widgets.length, before + 1);
		assert.equal(widgets.at(-1)?.[0], "pending-asks");
	});

	test("open asks stay the widget nearest the editor after the fork live view mounts", async () => {
		const events = makeEvents();
		const { ext, ctx, widgets } = await load({ events });
		await ext.callTool("asks", { action: "add", text: "pick a name", options }, ctx);
		const { LiveView } = await import("../../src/llm_prompts/prompts/pi/extensions/pi-context/live-view.ts");
		const { Registry } = await import("../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts");
		const registry = new Registry();
		new LiveView(registry, undefined, events).bind({ hasUI: true, ui: { setWidget: (key: string, content?: unknown) => widgets.push([key, content]) } } as any);
		registry.start({ id: "r1", name: "scout", role: "reader", state: "running", task: "t", startedAt: 1_000 });
		assert.notEqual(widgets.at(-2)?.[0], "pending-asks");
		assert.equal(widgets.at(-1)?.[0], "pending-asks");
	});

	test("add with an id is rejected, as add assigns the id", async () => {
		const { ext, ctx, lastWidget } = await load();
		await assert.rejects(ext.callTool("asks", { action: "add", text: "ok to push?", options, id: "push" }, ctx), /add assigns its own id/);
		assert.equal(lastWidget(), undefined);
	});

	test("the ASK lines of a tool result pin nothing, as they are a delegate's questions for the lead", async () => {
		const { ext, ctx, lastWidget } = await load();
		for (const toolName of ["bash", "fork", "codemode"]) await ext.fire("tool_result", { toolCallId: toolName, toolName, content: [{ type: "text", text: "report\nASK: use A or B?" }], isError: false }, ctx);
		assert.equal(lastWidget(), undefined);
	});

	test("an answered ask_user call resolves the open asks it names, and a cancelled or failed one resolves none", async () => {
		const { ext, ctx, lastWidget } = await load();
		const askUser = async (toolCallId: string, details: object, isError = false) => {
			await ext.fire("tool_call", { toolCallId, toolName: "ask_user", input: { question: "a1: which name?" } }, ctx);
			await ext.fire("tool_result", { toolCallId, toolName: "ask_user", content: [{ type: "text", text: "answer" }], details, isError }, ctx);
		};
		await ext.callTool("asks", { action: "add", text: "pick a name", options }, ctx);
		await askUser("u1", { cancelled: true });
		await askUser("u2", { cancelled: false }, true);
		assert.match(lastWidget()!.join("\n"), /pick a name/);
		await ext.fire("tool_call", { toolCallId: "u3", toolName: "ask_user", input: { questions: [{ question: "which one?" }], context: "Re-asking a1." } }, ctx);
		await ext.callTool("asks", { action: "add", text: "later a1", options }, ctx);
		await ext.fire("tool_result", { toolCallId: "u3", toolName: "ask_user", content: [{ type: "text", text: "A" }], details: { cancelled: false }, isError: false }, ctx);
		assert.deepEqual(lastWidget(), ["Pending asks \u00b7 1 \u00b7 /answer", " a2  later a1 [Nova / Vega]"]);
	});

	test("an answered ask_user call that names no pinned ask leaves every ask open", async () => {
		const { ext, ctx, lastWidget } = await load();
		await ext.callTool("asks", { action: "add", text: "review prompts#1767", options }, ctx);
		await ext.callTool("asks", { action: "add", text: "publish the release", options }, ctx);
		await ext.fire("tool_call", { toolCallId: "u1", toolName: "ask_user", input: { question: "Which option should I build (a11 or a2x)?" } }, ctx);
		await ext.fire("tool_result", { toolCallId: "u1", toolName: "ask_user", content: [{ type: "text", text: "1" }], details: { cancelled: false }, isError: false }, ctx);
		assert.deepEqual(lastWidget(), ["Pending asks \u00b7 2 \u00b7 /answer", " a1  review prompts#1767 [Nova / Vega]", " a2  publish the release [Nova / Vega]"]);
	});

	test("an ask renders its markdown, so a link shows its text rather than the raw syntax", async () => {
		initTheme();
		const { ext, ctx, lastWidget } = await load();
		await ext.callTool("asks", { action: "add", text: "merge [PR #2374](https://github.com/o/r/pull/2374) **now**?", options }, ctx);
		const [, row] = lastWidget(200)!;
		assert.match(row, /^ a1  merge PR #2374 .*now\?/);
		assert.doesNotMatch(row, /\]\(|\*\*/);
		assert.ok(lastWidget(20)!.every((line) => line.length <= 20));
	});

	test("each ask stays on one line, cut with an ellipsis, under a header that counts the asks", async () => {
		const { ext, ctx, lastWidget } = await load();
		await ext.callTool("asks", { action: "add", text: "relaunch this session\nwith the hook server on", options }, ctx);
		await ext.callTool("asks", { action: "add", text: "ok?", options }, ctx);
		assert.deepEqual(lastWidget(24), ["Pending asks \u00b7 2 \u00b7 /a...", " a1  relaunch this se...", " a2  ok? [Nova / Vega]"]);
	});

	test("without a UI nothing is drawn", async () => {
		const { ext, widgets } = await load();
		const headless = ext.makeCtx({ hasUI: false, ui: { setWidget: () => widgets.push(["x", []]) } as any });
		await ext.callTool("asks", { action: "add", text: "q", options }, headless);
		await ext.fire("session_start", {}, headless);
		assert.deepEqual(widgets, []);
	});

	test("without a UI the restate rule is injected once per branch", async () => {
		const { ext } = await load();
		const branch: unknown[] = [];
		const headless = ext.makeCtx({ hasUI: false, sessionManager: { getBranch: () => branch } as any });
		const first = await ext.fire("before_agent_start", { prompt: "hi" }, headless);
		assert.match(first.message.content, /MUST restate EVERY pending ask/);
		assert.equal(first.message.display, false);
		branch.push({ type: "custom_message", customType: first.message.customType });
		assert.equal(await ext.fire("before_agent_start", { prompt: "again" }, headless), undefined);
		assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, (await load()).ctx), undefined);
	});

	test("with a UI and PI_CONTEXT_HEADLESS=1 the restate rule is injected, but not in a delegate", async () => {
		const { ext, ctx } = await load();
		process.env.PI_CONTEXT_HEADLESS = "1";
		try {
			assert.match((await ext.fire("before_agent_start", { prompt: "hi" }, ctx)).message.content, /MUST restate EVERY pending ask/);
			process.env.PI_CONTEXT_CHILD = "handshake.json";
			assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, (await load()).ctx), undefined);
		} finally {
			delete process.env.PI_CONTEXT_HEADLESS;
			delete process.env.PI_CONTEXT_CHILD;
		}
	});

	test("reminds the model of open asks once every 5 user turns", async () => {
		const { ext, ctx } = await load();
		const branch: any[] = [];
		const reminded = ext.makeCtx({ ui: ctx.ui, sessionManager: { getBranch: () => branch } as any });
		const turn = async () => {
			const result = await ext.fire("before_agent_start", { prompt: "hi" }, reminded);
			branch.push({ type: "message", message: { role: "user" } });
			if (result) branch.push({ type: "custom_message", customType: result.message.customType });
			return result?.message;
		};
		assert.equal(await turn(), undefined);
		await ext.callTool("asks", { action: "add", text: "pick a name", options }, reminded);
		branch.push(...ext.pi.appended.map(([customType, data]) => ({ type: "custom", customType, data })));
		for (let quiet = 0; quiet < 4; quiet++) assert.equal(await turn(), undefined);
		const message = await turn();
		assert.equal(message.content, "[asks] still open: a1. Resolve any you have answered, re-ask through ask_user any that block work, naming each id, and leave the rest.");
		assert.equal(message.display, false);
		assert.equal(await turn(), undefined);
	});

	test("after a compaction on a branch that used asks, the next prompt names the live open asks once, or none", async () => {
		const { ext, ctx } = await load();
		const branch: any[] = [];
		const compacted = ext.makeCtx({ ui: ctx.ui, sessionManager: { getBranch: () => branch } as any });
		const turn = async () => {
			const result = await ext.fire("before_agent_start", { prompt: "hi" }, compacted);
			branch.push({ type: "message", message: { role: "user" } });
			if (result) branch.push({ type: "custom_message", customType: result.message.customType });
			return result?.message.content;
		};
		const compact = () => branch.push(...ext.pi.appended.splice(0).map(([customType, data]) => ({ type: "custom", customType, data })), { type: "compaction" });
		compact();
		assert.equal(await turn(), undefined);
		for (const text of ["old", "live"]) await ext.callTool("asks", { action: "add", text, options }, ctx);
		await ext.callTool("asks", { action: "resolve", id: "a1" }, ctx);
		compact();
		assert.equal(await turn(), "[asks] after compaction, the open asks are: a2. Any other ask the summary names is resolved.");
		assert.equal(await turn(), undefined);
		await ext.callTool("asks", { action: "resolve", id: "a2" }, compacted);
		compact();
		assert.equal(await turn(), "[asks] after compaction, no asks are open. Any ask the summary names is resolved.");
	});

	test("after a compaction during a run, the reminder is saved once as a message, and model requests get no unsaved reminder", async () => {
		const { ext, ctx } = await load();
		const branch: any[] = [];
		const running = ext.makeCtx({ ui: ctx.ui, sessionManager: { getBranch: () => branch } as any });
		await ext.callTool("asks", { action: "add", text: "live", options }, ctx);
		branch.push(...ext.pi.appended.splice(0).map(([customType, data]) => ({ type: "custom", customType, data })), { type: "compaction" });
		assert.equal(((await ext.fire("context", { messages: [] }, running)) as any)?.messages, undefined);
		await ext.fire("session_compact", {}, running);
		assert.deepEqual(ext.pi.sentMessages, [[{ customType: "pending-asks-remind", content: "[asks] after compaction, the open asks are: a1. Any other ask the summary names is resolved.", display: false }, { deliverAs: "steer" }]]);
	});

	test("/answer <id> <text> sends the answer and resolves the ask", async () => {
		const { ext, ctx, lastWidget } = await load();
		await ext.callTool("asks", { action: "add", text: "pick a name", options }, ctx);
		await ext.runCommand("answer", "a1 call it  Nova", ctx);
		assert.deepEqual(ext.pi.sent, [["Answer to a1: call it  Nova", { deliverAs: "steer" }]]);
		assert.equal(lastWidget(), undefined);
	});

	test("/answer offers an ask's options in a choice box, with a free-text choice", async () => {
		const { ext, ctx } = await load();
		const shown: string[][] = [];
		const picks = ["Nova - short and bright", "Type my own answer", undefined];
		Object.assign(ctx.ui, { select: async (_title: string, items: string[]) => (shown.push(items), picks.shift()), editor: async () => "Orion" });
		for (const text of ["name?", "other name?", "third?"]) await ext.callTool("asks", { action: "add", text, options }, ctx);
		for (const id of ["a1", "a2", "a3"]) await ext.runCommand("answer", id, ctx);
		assert.deepEqual(shown[0], ["Nova - short and bright", "Vega", "Type my own answer", "More info", "Skip"]);
		assert.deepEqual(ext.pi.sent.map(([text]) => text), ["Answer to a1: Nova", "Answer to a2: Orion"]);
		assert.deepEqual(openIds(ext), ["a3"]);
		await assert.rejects(ext.callTool("asks", { action: "resolve", id: "a3", options }, ctx), /options are only for add/);
	});

	test("choosing More info sends the question and leaves the ask open", async () => {
		const { ext, ctx } = await load();
		const picks = ["More info"];
		Object.assign(ctx.ui, { select: async () => picks.shift(), editor: async () => "why Nova?" });
		await ext.callTool("asks", { action: "add", text: "name?", options }, ctx);
		await ext.runCommand("answer", "a1", ctx);
		assert.deepEqual(ext.pi.sent, [["Question about a1 (still open): why Nova?", { deliverAs: "steer" }]]);
		assert.deepEqual(openIds(ext), ["a1"]);
	});

	test("/answer with no id steps through every open ask and sends the answers chosen, multiline ones too, as one message", async () => {
		const { ext, ctx } = await load();
		const titles: string[] = [];
		const picks = ["Nova - short and bright", "Type my own answer", "Skip"];
		Object.assign(ctx.ui, { select: async (title: string) => (titles.push(title), picks.shift()), editor: async () => "Orion\nor Rigel" });
		for (const text of ["name?", "other name?", "third?"]) await ext.callTool("asks", { action: "add", text, options }, ctx);
		await ext.runCommand("answer", "", ctx);
		assert.deepEqual(titles, ["a1 (1/3): name?", "a2 (2/3): other name?", "a3 (3/3): third?"]);
		assert.deepEqual(ext.pi.sent, [["Answers:\na1: Nova\na2: Orion\n  or Rigel", { deliverAs: "steer" }]]);
		assert.deepEqual(openIds(ext), ["a3"]);
	});

	test("dismissing the batch sends the answers chosen before it, or nothing", async () => {
		const { ext, ctx } = await load();
		const picks = [undefined, "Vega", undefined];
		Object.assign(ctx.ui, { select: async () => picks.shift() });
		for (const text of ["name?", "other name?"]) await ext.callTool("asks", { action: "add", text, options }, ctx);
		await ext.runCommand("answer", "", ctx);
		assert.deepEqual(ext.pi.sent, []);
		await ext.runCommand("answer", "", ctx);
		assert.deepEqual(ext.pi.sent, [["Answers:\na1: Vega", { deliverAs: "steer" }]]);
		assert.deepEqual(openIds(ext), ["a2"]);
	});

	test("add needs two or more options, and the widget shows their titles", async () => {
		const { ext, ctx, lastWidget } = await load();
		for (const few of [undefined, [], [{ title: "Done" }]]) await assert.rejects(ext.callTool("asks", { action: "add", text: "publish the release", options: few }, ctx), /asks add needs 2\+ options, recommended first/);
		await ext.callTool("asks", { action: "add", text: "publish the release", options: [{ title: "Done" }, { title: "Not yet" }] }, ctx);
		assert.deepEqual(lastWidget(), ["Pending asks \u00b7 1 \u00b7 /answer", " a1  publish the release [Done / Not yet]"]);
	});

	test("the widget stays within pi's ten line cap", async () => {
		const { ext, ctx, lastWidget } = await load(undefined, { maxPendingAsks: 20 });
		for (let n = 1; n <= 12; n++) await ext.callTool("asks", { action: "add", text: `question ${n}?`, options }, ctx);
		const lines = lastWidget()!;
		assert.equal(lines.length, 10);
		assert.match(lines.at(-1)!, /^\.\.\. \(\d+ more\)$/);
		assert.deepEqual(lastWidget(8)!.filter((line) => line.length > 8), []);
	});
});

describe("asks tied to a PR", () => {
	async function withGh(state: object) {
		const bin = tempDir("gh-bin");
		const file = path.join(bin, "pr.json");
		fs.writeFileSync(path.join(bin, "gh"), `#!/bin/sh\ncat ${file}\n`, { mode: 0o755 });
		const set = (next: object) => fs.writeFileSync(file, JSON.stringify(next));
		set(state);
		const saved = process.env.PATH;
		process.env.PATH = `${bin}${path.delimiter}${saved}`;
		return { set, restore: () => void (process.env.PATH = saved) };
	}
	const open = { state: "OPEN", isDraft: false, comments: [], reviews: [], data: { repository: { pullRequest: { reviewThreads: { nodes: [] } } } } };
	const withThreads = (nodes: object[]) => ({ ...open, data: { repository: { pullRequest: { reviewThreads: { nodes } } } } });
	const thread = (isResolved: boolean, url: string) => ({ isResolved, comments: { nodes: [{ url }] } });

	for (const [label, state, words] of [
		["merges", { ...open, state: "MERGED" }, "merged"],
		["closes", { ...open, state: "CLOSED" }, "closed"],
		["goes back to draft", { ...open, isDraft: true }, "went back to draft"],
	] as const) {
		test(`an ask is resolved and the lead told once its PR ${label}`, async () => {
			const gh = await withGh(open);
			try {
				const { ext, ctx } = await load();
				await ext.callTool("asks", { action: "add", text: "approve?", options, pr: "acme/app#7" }, ctx);
				assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctx), undefined);
				gh.set(state);
				const result = await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				assert.match(result.message.content, new RegExp(`resolved a1: PR acme/app#7 ${words}`));
				assert.deepEqual(openIds(ext), []);
			} finally {
				gh.restore();
			}
		});
	}

	test("an ask on a PR with an unresolved review thread is refused", async () => {
		const gh = await withGh(withThreads([thread(true, "https://github.com/acme/app/pull/7#discussion_r1"), thread(false, "https://github.com/acme/app/pull/7#discussion_r2")]));
		try {
			const { ext, ctx } = await load();
			await assert.rejects(ext.callTool("asks", { action: "add", text: "approve?", options, pr: "acme/app#7" }, ctx), /unresolved review threads: https:\/\/github.com\/acme\/app\/pull\/7#discussion_r2/);
			assert.deepEqual(openIds(ext), []);
		} finally {
			gh.restore();
		}
	});

	test("concurrent adds get distinct ids and respect the pending cap", async () => {
		const { ext, ctx } = await load(undefined, { maxPendingAsks: 10 });
		const adds = Array.from({ length: 12 }, (_, n) => ext.callTool("asks", { action: "add", text: `q${n}`, options }, ctx));
		const results = await Promise.allSettled(adds);
		assert.equal(results.filter((r) => r.status === "fulfilled").length, 10);
		assert.deepEqual(openIds(ext), Array.from({ length: 10 }, (_, n) => `a${n + 1}`));
	});

	test("an add linked to a PR is pinned past the pending cap", async () => {
		const gh = await withGh(withThreads([]));
		try {
			const { ext, ctx } = await load(undefined, { maxPendingAsks: 2 });
			const adds = Array.from({ length: 4 }, (_, n) => ext.callTool("asks", { action: "add", text: `q${n}`, options, pr: `acme/app#${n}` }, ctx));
			assert.ok((await Promise.allSettled(adds)).every((r) => r.status === "fulfilled"));
			await assert.rejects(ext.callTool("asks", { action: "add", text: "no pr", options }, ctx), /2 asks already wait/);
		} finally {
			gh.restore();
		}
	});

	test("a review ask on a PR with an unresolved review thread is pinned and never flagged for threads", async () => {
		const gh = await withGh(withThreads([thread(false, "https://github.com/acme/app/pull/7#discussion_r2")]));
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "review?", options, pr: "acme/app#7", review: true }, ctx);
			assert.deepEqual(openIds(ext), ["a1"]);
			assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctx), undefined);
			assert.deepEqual(openIds(ext), ["a1"]);
		} finally {
			gh.restore();
		}
	});

	test("an ask on a PR with only resolved review threads is pinned", async () => {
		const gh = await withGh(withThreads([thread(true, "https://github.com/acme/app/pull/7#discussion_r1")]));
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "approve?", options, pr: "acme/app#7" }, ctx);
			assert.deepEqual(openIds(ext), ["a1"]);
		} finally {
			gh.restore();
		}
	});

	test("an ask pinned on a PR that is already a draft stays open", async () => {
		const gh = await withGh({ ...open, isDraft: true });
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "approve?", options, pr: "acme/app#7" }, ctx);
			assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctx), undefined);
			assert.deepEqual(openIds(ext), ["a1"]);
		} finally {
			gh.restore();
		}
	});

	test("a review thread opened after the ask was pinned flags the ask once, naming the thread", async () => {
		const gh = await withGh(withThreads([]));
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "approve?", options, pr: "acme/app#7" }, ctx);
			assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctx), undefined);
			gh.set(withThreads([thread(false, "https://github.com/acme/app/pull/7#discussion_r9")]));
			const result = await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.match(result.message.content, /a1: PR acme\/app#7 has unresolved review threads: https:\/\/github.com\/acme\/app\/pull\/7#discussion_r9/);
			assert.deepEqual(openIds(ext), ["a1"]);
			assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctx), undefined);
		} finally {
			gh.restore();
		}
	});

	test("new comments or reviews flag the ask and leave it open", async () => {
		const gh = await withGh(open);
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "approve?", options, pr: "acme/app#7" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			gh.set({ ...open, reviews: [{}] });
			const result = await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.match(result.message.content, /a1: PR acme\/app#7 has new comments or reviews/);
			assert.deepEqual(openIds(ext), ["a1"]);
			assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctx), undefined);
		} finally {
			gh.restore();
		}
	});

	test("a review ask is not resolved by an agent's [LLM] reply in a review thread", async () => {
		const gh = await withGh({ ...open });
		const llmReviews = (nodes: object[]) => ({ data: { repository: { pullRequest: { reviewThreads: { nodes: [] }, reviews: { nodes } } } } });
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "review?", options, pr: "acme/app#7", review: true }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			const me = { author: { login: "me" } };
			gh.set({ ...open, reviews: [{ ...me, id: "R1", body: "" }], ...llmReviews([{ id: "R1", body: "", comments: { nodes: [{ body: "[LLM] Fixed." }] } }]) });
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.deepEqual(openIds(ext), ["a1"]);
			gh.set({ ...open, reviews: [{ ...me, id: "R1", body: "" }, { ...me, id: "R2", body: "[LLM] Done." }], ...llmReviews([{ id: "R1", body: "", comments: { nodes: [{ body: "[LLM] Fixed." }] } }, { id: "R2", body: "[LLM] Done.", comments: { nodes: [] } }]) });
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.deepEqual(openIds(ext), ["a1"]);
			gh.set({ ...open, reviews: [{ ...me, id: "R1", body: "" }, { ...me, id: "R3", body: "" }], ...llmReviews([{ id: "R1", body: "", comments: { nodes: [{ body: "[LLM] Fixed." }] } }, { id: "R3", body: "", comments: { nodes: [{ body: "please change" }] } }]) });
			const result = await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.match(result.message.content, /resolved a1: PR acme\/app#7 was reviewed/);
		} finally {
			gh.restore();
		}
	});

	test("a review ask is resolved once the user reviews the PR, not on a bot review", async () => {
		const gh = await withGh({ ...open });
		try {
			const { ext, ctx } = await load();
			await ext.callTool("asks", { action: "add", text: "review?", options, pr: "acme/app#7", review: true }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			gh.set({ ...open, reviews: [{ author: { login: "copilot-pull-request-reviewer" } }] });
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.deepEqual(openIds(ext), ["a1"]);
			gh.set({ ...open, reviews: [{ author: { login: "copilot-pull-request-reviewer" } }, { author: { login: "me" } }] });
			const result = await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			assert.match(result.message.content, /resolved a1: PR acme\/app#7 was reviewed/);
			assert.deepEqual(openIds(ext), []);
		} finally {
			gh.restore();
		}
	});
});
