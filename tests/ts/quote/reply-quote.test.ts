import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension } from "../helpers.ts";

const user = (id: string, text: string) => ({ type: "message", id, message: { role: "user", content: [{ type: "text", text }] } });
const assistant = (id: string, text: string | string[], stopReason = "stop") => ({
	type: "message",
	id,
	message: { role: "assistant", stopReason, content: [text].flat().map((part) => ({ type: "text", text: part })) },
});
const wake = (id: string) => ({ type: "custom_message", id, customType: "fork-results", content: "[fork a done]" });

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

	test("a quote the model wrote is replaced by the extension's quote", async () => {
		const { ext, ctx, render } = await setup([user("u1", "fix the build")]);
		const written = "> fix build\n> please\n\nFixed.";
		await ext.fire("message_end", { message: assistant("a1", written).message }, ctx);
		assert.equal(render(written), "> fix the build\n\nFixed.");
	});

	test("a reply after a wake gets no quote once the user message had a text reply", async () => {
		const branch = [user("u1", "fix the build"), assistant("a1", "Waiting."), wake("w1")];
		const { ext, ctx, render } = await setup(branch);
		await ext.fire("message_end", { message: assistant("a2", "> fix the build\n\nDone.").message }, ctx);
		assert.equal(render("> fix the build\n\nDone."), "Done.");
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
