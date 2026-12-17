import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { loadExtension } from "../helpers.ts";

const user = (id: string, text: string) => ({ type: "message", id, message: { role: "user", content: [{ type: "text", text }] } });
const assistant = (id: string, text: string | string[], stopReason = "stop") => ({
	type: "message",
	id,
	message: { role: "assistant", stopReason, content: [text].flat().map((part) => ({ type: "text", text: part })) },
});
const wake = (id: string, content = "[fork a done]", details?: unknown) => ({ type: "custom_message", id, customType: "pi-context-results", content, details });
const note = (id: string, customType: string, content = "note") => ({ type: "custom_message", id, customType, content });
const toolCall = (id: string, name: string, args: Record<string, unknown>) => ({
	type: "message",
	id,
	message: { role: "assistant", stopReason: "toolUse", content: [{ type: "toolCall", id: `${id}-call`, name, arguments: args }] },
});
const toolResult = (id: string) => ({ type: "message", id, message: { role: "toolResult", content: [{ type: "text", text: "ok" }] } });

async function setup(branch: unknown[]) {
	const ext = await loadExtension("reply-quote/index");
	const ctx = ext.makeCtx({ sessionManager: { ...ext.ctx.sessionManager, getBranch: () => branch } });
	await ext.fire("session_start", {}, ctx);
	const render = (markdown: string, options: Record<string, unknown> = {}) =>
		ext.pi.markdownTransformer(markdown, { messageType: "assistant", isStreaming: false, ...options }) as string;
	return { ext, ctx, render };
}

describe("reply-quote", () => {
	test("the first text reply of a run quotes the user message, and later text in that run does not", async () => {
		const branch = [user("u1", "fix the build"), assistant("a1", "", "toolUse")];
		const { ext, ctx, render } = await setup(branch);
		await ext.fire("message_end", { message: assistant("a2", "Checking.", "toolUse").message }, ctx);
		assert.equal(render("Checking."), "> fix the build\n\nChecking.");
		branch.push(assistant("a2", "Checking.", "toolUse"));
		await ext.fire("message_end", { message: assistant("a3", "Fixed.").message }, ctx);
		assert.equal(render("Fixed."), "Fixed.");
	});

	test("a steered ask answer does not replace the typed user message a reply quotes", async () => {
		const branch = [user("u1", "fix the build [#u1]"), assistant("a1", "", "toolUse"), toolResult("t1"), user("s1", "Answers:\nq1: yes"), assistant("a2", "")];
		const { ext, ctx, render } = await setup(branch);
		await ext.fire("message_end", { message: assistant("a3", "Done.").message }, ctx);
		assert.equal(render("Done."), "> fix the build\n\nDone.");
	});

	test("a quote the model wrote is replaced by the canonical quote of the user message it names", async () => {
		const { ext, ctx, render } = await setup([user("u1", "fix the build")]);
		const written = "> FIX the build\n> please\n\nFixed.";
		await ext.fire("message_end", { message: assistant("a1", written).message }, ctx);
		assert.equal(render(written), "> fix the build\n\nFixed.");
	});

	test("a reply in a turn a wake started gets no quote", async () => {
		const branch = [user("u1", "fix the build"), assistant("a1", "Waiting."), wake("w1")];
		const { ext, ctx, render } = await setup(branch);
		await ext.fire("message_end", { message: assistant("a2", "Done.").message }, ctx);
		assert.equal(render("Done."), "Done.");
	});

	test("a reply woken by a fork result quotes the user message whose turn started that fork", async () => {
		const forked = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "")];
		const later = [user("u2", "unrelated"), assistant("a3", "Ok.")];
		const { ext, ctx, render } = await setup([...forked, ...later, wake("w1", "results", { forks: [{ name: "rev" }] })]);
		await ext.fire("message_end", { message: assistant("a4", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "> review the PR\n\nReview done.");
	});

	test("a fork started from codemode is found by the name in the wake text", async () => {
		const code = 'await tools.fork({ name: "rev", task: "review" })';
		const { ext, ctx, render } = await setup([user("u1", "review the PR"), toolCall("a1", "codemode", { code }), toolResult("t1"), assistant("a2", ""), wake("w1", "[fork rev done]")]);
		await ext.fire("message_end", { message: assistant("a3", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "> review the PR\n\nReview done.");
	});

	test("a streamed reply works out its quote once, not on every render", async () => {
		let reads = 0;
		const asked = user("u1", "fix the build");
		const counted = { type: "message", id: "u1", get message() {
			reads++;
			return asked.message;
		} };
		const { ext, ctx, render } = await setup([counted]);
		await ext.fire("message_start", { message: assistant("a1", "").message }, ctx);
		assert.equal(render("Fix", { isStreaming: true }), "> fix the build\n\nFix");
		const once = reads;
		for (const partial of ["Fixe", "Fixed", "Fixed."]) assert.equal(render(partial, { isStreaming: true }), `> fix the build\n\n${partial}`);
		assert.equal(reads, once);
	});

	test("a codemode call that only names a fork does not count as starting it", async () => {
		const started = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "")];
		const cancelled = [user("u2", "stop it"), toolCall("a3", "codemode", { code: 'await tools.fork_cancel({ name: "rev" }); log("fork({ name: \'rev\' })")' }), toolResult("t2"), assistant("a4", "Stopped.")];
		const { ext, ctx, render } = await setup([...started, ...cancelled, wake("w1", "[fork rev done]")]);
		await ext.fire("message_end", { message: assistant("a5", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "> review the PR\n\nReview done.");
	});

	test("a fork started in a wake turn quotes the user message that started the first fork", async () => {
		const first = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "")];
		const second = [wake("w1", "[fork rev done]"), toolCall("a3", "fork", { name: "fix", task: "fix" }), toolResult("t2"), assistant("a4", "")];
		const { ext, ctx, render } = await setup([...first, ...second, wake("w2", "[fork fix done]")]);
		await ext.fire("message_end", { message: assistant("a5", "Fixed.").message }, ctx);
		assert.equal(render("Fixed."), "> review the PR\n\nFixed.");
	});

	test("a quote the model wrote picks the user message it names, and an unknown one shows no quote", async () => {
		const branch = [user("u1", "Fix   the BUILD please"), assistant("a1", "Fixed."), user("u2", "now the docs"), assistant("a2", "Done.")];
		const { ext, ctx, render } = await setup(branch);
		const chosen = "> fix the build...\n\nAlso fixed.";
		await ext.fire("message_end", { message: assistant("a3", chosen).message }, ctx);
		assert.equal(render(chosen), "> Fix the BUILD please\n\nAlso fixed.");
		const unknown = "> something else\n\nHm.";
		await ext.fire("message_end", { message: assistant("a4", unknown).message }, ctx);
		assert.equal(render(unknown), "Hm.");
	});

	test("each typed user message gets the next short id, and extension messages get none", async () => {
		const branch = [user("u1", "fix the build [#u1]"), assistant("a1", "Fixed.")];
		const { ext, ctx } = await setup(branch);
		assert.deepEqual(await ext.fire("input", { text: "now the docs", source: "interactive" }, ctx), { action: "transform", text: "now the docs\n\n[#u2]" });
		assert.deepEqual(await ext.fire("input", { text: "/skill:x y", source: "interactive" }, ctx), { action: "transform", text: "/skill:x y\n\n[#u3]" });
		for (const [text, source] of [["note", "extension"], ["task", "rpc"], ["/tpl x", "interactive"]]) assert.equal(await ext.fire("input", { text, source }, ctx), undefined);
	});

	test("a very long session branch still gets the next id", async () => {
		const branch: unknown[] = Array.from({ length: 200_000 }, (_, i) => assistant(`a${i}`, "ok"));
		branch.push(user("u1", "fix the build [#u1]"));
		const { ext, ctx } = await setup(branch);
		assert.deepEqual(await ext.fire("input", { text: "go", source: "interactive" }, ctx), { action: "transform", text: "go\n\n[#u2]" });
	});

	test("the user message display hides its id tag", async () => {
		const { ext } = await setup([]);
		const show = (markdown: string) => ext.pi.markdownTransformer(markdown, { messageType: "user", isStreaming: false }) as string;
		assert.equal(show("fix the build\n\n[#u3]"), "fix the build");
		assert.equal(show("see [#u3] above"), "see [#u3] above");
		assert.deepEqual(ext.pi.markdownTransformerOptions, { messageTypes: ["assistant", "user"] });
	});

	test("a quote naming a message id picks that user message, and the id stays out of the quote", async () => {
		const branch = [user("u1", "fix the build\n\n[#u1]"), assistant("a1", "Fixed."), user("u2", "now the docs\n\n[#u2]"), assistant("a2", "Done.")];
		const { ext, ctx, render } = await setup(branch);
		const chosen = "> #u1\n\nAlso fixed.";
		await ext.fire("message_end", { message: assistant("a3", chosen).message }, ctx);
		assert.equal(render(chosen), "> fix the build\n\nAlso fixed.");
		const unknown = "> #u9\n\nHm.";
		await ext.fire("message_end", { message: assistant("a4", unknown).message }, ctx);
		assert.equal(render(unknown), "Hm.");
		const words = "> now the docs\n\nSure.";
		await ext.fire("message_end", { message: assistant("a5", words).message }, ctx);
		assert.equal(render(words), "> now the docs\n\nSure.");
	});

	for (const restored of [false, true]) {
		test(`${restored ? "a restored" : "a live"} reply that opens with an emoji then a message id quotes that user message, not the latest`, async () => {
			const branch = [user("u1", "fix the build\n\n[#u1]"), assistant("a1", "Fixed."), user("u2", "now the docs\n\n[#u2]")];
			const shown = async (written: string) => {
				if (restored) return (await setup([...branch, assistant("a9", written)])).render(written, { messageId: "a9" });
				const { ext, ctx, render } = await setup(branch);
				await ext.fire("message_end", { message: assistant("a9", written).message }, ctx);
				return render(written);
			};
			assert.equal(await shown("\u{1F6F0}\uFE0F > #u1\n\nAlso fixed."), "> fix the build\n\n\u{1F6F0}\uFE0F Also fixed.");
			assert.equal(await shown("\u{1F6F0}\uFE0F\n\n> #u9\n\nHm."), "\u{1F6F0}\uFE0F\n\nHm.");
		});
	}

	test("a message id marker with the answer on the same line shows the quote, then the answer as plain text", async () => {
		const branch = [user("u1", "fix the build\n\n[#u1]"), assistant("a1", "Fixed."), user("u2", "now the docs\n\n[#u2]")];
		const { ext, ctx, render } = await setup(branch);
		for (const [written, shown] of [
			["> #u1 Also fixed.", "> fix the build\n\nAlso fixed."],
			["\u{1F6F0}\uFE0F > #u1 Also fixed.", "> fix the build\n\n\u{1F6F0}\uFE0F Also fixed."],
			["Done.\n\n> #u1 Also fixed.", "> now the docs\n\nDone.\n\n> fix the build\n\nAlso fixed."],
		]) {
			await ext.fire("message_end", { message: assistant("a9", written).message }, ctx);
			assert.equal(render(written), shown);
		}
	});

	test("a message id written elsewhere in a reply is hidden, except in code", async () => {
		const { ext, ctx, render } = await setup([user("u1", "fix the build\n\n[#u1]")]);
		const written = "Fixed (#u1), see [#u1] and per #u1.\n\n`#u1`\n\n```\n#u1\n```";
		await ext.fire("message_end", { message: assistant("a1", written).message }, ctx);
		assert.equal(render(written), "> fix the build\n\nFixed, see and per.\n\n`#u1`\n\n```\n#u1\n```");
	});

	test("a quote naming a message id mid-message renders as that user message", async () => {
		const branch = [user("u1", "fix the build\n\n[#u1]"), assistant("a1", "Fixed."), user("u2", "now the docs\n\n[#u2]")];
		const { ext, ctx, render } = await setup(branch);
		const written = "Done.\n\n> #u1\n\nAlso fixed.";
		await ext.fire("message_end", { message: assistant("a2", written).message }, ctx);
		assert.equal(render(written), "> now the docs\n\nDone.\n\n> fix the build\n\nAlso fixed.");
	});

	test("a user message is quoted once: a later reply on it shows no quote unless the model names it", async () => {
		const forked = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "Started.")];
		const { ext, ctx, render } = await setup([...forked, wake("w1", "[fork rev done]")]);
		await ext.fire("message_end", { message: assistant("a3", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "Review done.");
		const named = "> review the PR\n\nReview done.";
		await ext.fire("message_end", { message: assistant("a3", named).message }, ctx);
		assert.equal(render(named), "> review the PR\n\nReview done.");
	});

	test("a fork wake quotes its asker only once across several wakes", async () => {
		const forked = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "")];
		const first = [wake("w1", "[fork rev done]"), assistant("a3", "Review done.")];
		const branch = [...forked, ...first, wake("w2", "[fork rev done]")];
		const { render } = await setup(branch);
		assert.equal(render("Review done.", { messageId: "a3" }), "> review the PR\n\nReview done.");
		branch.push(assistant("a4", "Again."));
		assert.equal(render("Again.", { messageId: "a4" }), "Again.");
	});

	test("a model-written quote in its own first block counts as quoting that user message", async () => {
		const forked = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", ["> review the PR", "On it."])];
		const { ext, ctx, render } = await setup([...forked, wake("w1", "[fork rev done]")]);
		await ext.fire("message_end", { message: assistant("a3", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "Review done.");
	});

	for (const restored of [false, true]) {
		const how = restored ? "a restored" : "a live";
		const shown = async (branch: unknown[]) => {
			const reply = assistant("a9", "Review done.");
			if (restored) return (await setup([...branch, reply])).render("Review done.", { messageId: "a9" });
			const { ext, ctx, render } = await setup(branch);
			await ext.fire("message_end", { message: reply.message }, ctx);
			return render("Review done.");
		};
		const forked = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "")];

		test(`${how} reply to a fork wake keeps its quote when a context note follows the wake`, async () => {
			assert.equal(await shown([...forked, wake("w1", "[fork rev done]", { forks: [{ name: "rev" }] }), note("n1", "load-when")]), "> review the PR\n\nReview done.");
		});

		test(`${how} reply to a work wake gets no fork quote from an idle fork note before it`, async () => {
			assert.equal(await shown([...forked, wake("w1", "[fork rev done]", { forks: [{ name: "rev" }] }), note("w2", "work-links", "work: rev merged.")]), "Review done.");
		});

		test(`${how} reply to a fork wake keeps its quote when a work note that wakes nothing follows the wake`, async () => {
			const idle = { ...note("w2", "work-links", "work: rev merged."), details: { wakes: false } };
			assert.equal(await shown([...forked, wake("w1", "[fork rev done]", { forks: [{ name: "rev" }], wakes: true }), idle]), "> review the PR\n\nReview done.");
		});

		test(`${how} reply to a fork wake keeps its quote when work pickup and a steering note follow it`, async () => {
			assert.equal(await shown([...forked, wake("w1", "[fork rev done]", { forks: [{ name: "rev" }] }), note("n1", "work-pickup"), wake("n2", "the user sent fork rev: \"stop\". sent")]), "> review the PR\n\nReview done.");
		});
	}

	test("a streamed reply quotes only its first text block", async () => {
		const { ext, ctx, render } = await setup([user("u1", "fix the build")]);
		await ext.fire("message_start", { message: assistant("a1", "").message }, ctx);
		await ext.fire("message_update", { message: assistant("a1", ["Checking.", "Fix"]).message }, ctx);
		assert.equal(render("Checking.", { isStreaming: true }), "> fix the build\n\nChecking.");
		assert.equal(render("Fix", { isStreaming: true }), "Fix");
	});

	test("the quote is shortened to one line", async () => {
		const long = `can we make the quote\nreply stuff deterministic ${"x".repeat(200)}`;
		const { ext, ctx, render } = await setup([user("u1", long), wake("w1")]);
		const message = assistant("a2", "Done.").message;
		assert.equal(await ext.fire("message_end", { message }, ctx), undefined);
		const shown = render("Done.");
		const [quote, blank, rest] = shown.split("\n");
		assert.match(quote, /^> can we make the quote reply stuff deterministic x+\.\.\.$/);
		assert.ok(quote.length <= 90, quote);
		assert.deepEqual([blank, rest], ["", "Done."]);
		assert.equal(message.content[0].text, "Done.");
	});

	test("a restored reply quotes only its first text block, found through its entry id", async () => {
		const first = "> second\n\nAnswer two.";
		const branch = [user("u1", "first ask"), assistant("a1", "Waiting."), wake("w1"), assistant("a2", "Answer one."), user("u2", "second ask"), assistant("a3", [first, "More."])];
		const { render } = await setup(branch);
		assert.equal(render("Answer one.", { messageId: "a2" }), "Answer one.");
		assert.equal(render(first, { messageId: "a3" }), "> second ask\n\nAnswer two.");
		assert.equal(render("More.", { messageId: "a3" }), "More.");
	});
});

describe("reply-quote streaming", () => {
	test("a half-written message id marker does not quote the latest user message", async () => {
		const branch = [user("u1", "fix the build\n\n[#u1]"), assistant("a1", "Fixed."), user("u2", "now the docs\n\n[#u2]")];
		const { ext, ctx, render } = await setup(branch);
		await ext.fire("message_start", { message: { role: "assistant" } }, ctx);
		for (const partial of ["> #", "> #u"]) {
			await ext.fire("message_update", { message: assistant("a9", partial).message }, ctx);
			assert.doesNotMatch(render(partial, { isStreaming: true }), /now the docs/);
		}
		const done = "> #u1\n\nAlso fixed.";
		await ext.fire("message_update", { message: assistant("a9", done).message }, ctx);
		assert.equal(render(done, { isStreaming: true }), "> fix the build\n\nAlso fixed.");
	});
});
