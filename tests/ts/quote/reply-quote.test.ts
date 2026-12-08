import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension } from "../helpers.ts";

const user = (id: string, text: string) => ({ type: "message", id, message: { role: "user", content: [{ type: "text", text }] } });
const assistant = (id: string, text: string | string[], stopReason = "stop") => ({
	type: "message",
	id,
	message: { role: "assistant", stopReason, content: [text].flat().map((part) => ({ type: "text", text: part })) },
});
const wake = (id: string, content = "[fork a done]", details?: unknown) => ({ type: "custom_message", id, customType: "pi-context-results", content, details });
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
		const forked = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "Started.")];
		const later = [user("u2", "unrelated"), assistant("a3", "Ok.")];
		const { ext, ctx, render } = await setup([...forked, ...later, wake("w1", "results", { forks: [{ name: "rev" }] })]);
		await ext.fire("message_end", { message: assistant("a4", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "> review the PR\n\nReview done.");
	});

	test("a fork started from codemode is found by the name in the wake text", async () => {
		const code = 'await tools.fork({ name: "rev", task: "review" })';
		const { ext, ctx, render } = await setup([user("u1", "review the PR"), toolCall("a1", "codemode", { code }), toolResult("t1"), assistant("a2", "Started."), wake("w1", "[fork rev done]")]);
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
		const started = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "Started.")];
		const cancelled = [user("u2", "stop it"), toolCall("a3", "codemode", { code: 'await tools.fork_cancel({ name: "rev" }); log("fork({ name: \'rev\' })")' }), toolResult("t2"), assistant("a4", "Stopped.")];
		const { ext, ctx, render } = await setup([...started, ...cancelled, wake("w1", "[fork rev done]")]);
		await ext.fire("message_end", { message: assistant("a5", "Review done.").message }, ctx);
		assert.equal(render("Review done."), "> review the PR\n\nReview done.");
	});

	test("a fork started in a wake turn quotes the user message that started the first fork", async () => {
		const first = [user("u1", "review the PR"), toolCall("a1", "fork", { name: "rev", task: "review" }), toolResult("t1"), assistant("a2", "Started.")];
		const second = [wake("w1", "[fork rev done]"), toolCall("a3", "fork", { name: "fix", task: "fix" }), toolResult("t2"), assistant("a4", "Fixing.")];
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
