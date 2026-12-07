import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension } from "../helpers.ts";

const user = (id: string, text: string) => ({ type: "message", id, message: { role: "user", content: [{ type: "text", text }] } });
const assistant = (id: string, text: string, stopReason = "stop") => ({ type: "message", id, message: { role: "assistant", stopReason, content: [{ type: "text", text }] } });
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
	test("a reply in the run its user message started shows no quote", async () => {
		const branch = [user("u1", "fix the build"), assistant("a1", "", "toolUse")];
		const { ext, ctx, render } = await setup(branch);
		await ext.fire("message_end", { message: assistant("a2", "Fixed.").message }, ctx);
		assert.equal(render("Fixed."), "Fixed.");
	});

	test("a reply after a wake quotes the user message it answers, shortened to one line", async () => {
		const long = `can we make the quote\nreply stuff deterministic ${"x".repeat(200)}`;
		const branch = [user("u1", long), assistant("a1", "Waiting."), wake("w1")];
		const { ext, ctx, render } = await setup(branch);
		const message = assistant("a2", "Done.").message;
		assert.equal(await ext.fire("message_end", { message }, ctx), undefined);
		const shown = render("Done.");
		const [quote, blank, rest] = shown.split("\n");
		assert.match(quote, /^> can we make the quote reply stuff deterministic x+\.\.\.$/);
		assert.ok(quote.length <= 90, quote);
		assert.deepEqual([blank, rest], ["", "Done."]);
		assert.equal(message.content[0].text, "Done.");
	});

	test("a restored reply finds its user message through its entry id", async () => {
		const branch = [user("u1", "first ask"), assistant("a1", "Waiting."), wake("w1"), assistant("a2", "Answer one."), user("u2", "second ask"), assistant("a3", "Answer two.")];
		const { render } = await setup(branch);
		assert.equal(render("Answer one.", { messageId: "a2" }), "> first ask\n\nAnswer one.");
		assert.equal(render("Answer two.", { messageId: "a3" }), "Answer two.");
	});
});
