import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, describe, test } from "vitest";
import { loadExtension, useEnv } from "./helpers.ts";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { replyText } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/reply.ts";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "pi-context-reply-"));
afterAll(() => fs.rmSync(dir, { recursive: true }));
useEnv({ PI_CONTEXT_CHILD: undefined });

async function delegate(role: string) {
	const file = path.join(dir, `${role}.json`);
	fs.writeFileSync(file, JSON.stringify({ role }));
	process.env.PI_CONTEXT_CHILD = file;
	return loadExtension("pi-context/index", { ctx: { cwd: "/main" } });
}

const settle = (ext: Awaited<ReturnType<typeof delegate>>) => ext.fire("agent_before_settle", { outcome: "completed", entries: [], continue: false });

describe("the reply tool", () => {
	test("a reader and a writer get reply, and its result ends the turn with the arguments as details", async () => {
		for (const role of ["reader", "writer"]) {
			const ext = await delegate(role);
			const args = { outcome: "done", ref: "pr-1", text: "report" };
			const result = await ext.callTool("reply", args);
			assert.equal(result.terminate, true);
			assert.deepEqual(result.details, args);
		}
	});

	test("reply refuses a ref under the session temp dir, as that file is removed when the session ends", async () => {
		const ext = await delegate("reader");
		const result = await ext.callTool("reply", { outcome: "found-it", ref: "/tmp/pi-tmp-abc123/notes.md" });
		assert.equal(result.isError, true);
		assert.equal(result.terminate, undefined);
		assert.match(result.content[0].text, /temp dir/);
	});

	test("outside a delegate reply returns an error result and the session is not nudged", async () => {
		process.env.PI_CONTEXT_CHILD = "";
		const ext = await loadExtension("pi-context/index");
		const result = await ext.callTool("reply", { outcome: "done", ref: "" });
		assert.deepEqual([result.isError, result.terminate], [true, undefined]);
		assert.match(result.content[0].text, /Only a delegate/);
		assert.equal(await settle(ext), undefined);
	});

	test("a delegate that stops without calling reply is nudged again after each text-only turn, up to a cap", async () => {
		const ext = await delegate("reader");
		await ext.fire("before_agent_start", { systemPromptOptions: { contextFiles: [] } });
		const nudge = await settle(ext);
		assert.equal(nudge.continue, true);
		assert.match(nudge.entries[0].content, /call reply/);
		await ext.fire("agent_start", {});
		assert.equal((await settle(ext)).continue, true);
		await ext.fire("agent_start", {});
		assert.equal((await settle(ext)).continue, true);
		await ext.fire("agent_start", {});
		assert.equal(await settle(ext), undefined);
		await ext.fire("before_agent_start", { systemPromptOptions: { contextFiles: [] } });
		assert.equal((await settle(ext)).continue, true);
		await ext.fire("input", { text: "next" });
		assert.equal((await settle(ext)).continue, true);
	});

	test("a delegate with a live member is not nudged", async () => {
		const ext = await delegate("team");
		const registry = registryOf();
		registry.start({ id: "m", name: "m", role: "reader", state: "running", task: "t", startedAt: 1 });
		try {
			assert.equal(await settle(ext), undefined);
		} finally {
			registry.update("m", { state: "done" });
		}
	});

	test("reply from a delegate with a live member returns an error result and does not end the turn", async () => {
		const ext = await delegate("team");
		const registry = registryOf();
		registry.start({ id: "m2", name: "m2", role: "reader", state: "running", task: "t", startedAt: 1 });
		try {
			const result = await ext.callTool("reply", { outcome: "blocked-on-user", ref: "" });
			assert.deepEqual([result.isError, result.terminate], [true, undefined]);
			assert.match(result.content[0].text, /m2/);
		} finally {
			registry.update("m2", { state: "done" });
		}
		assert.equal((await ext.callTool("reply", { outcome: "done", ref: "" })).terminate, true);
	});

	test("reply from a delegate with a cold worker waiting on a stub returns an error result", async () => {
		const ext = await delegate("team");
		registryOf().addWaiter({ name: "w1", role: "writer", task: "t", startedAt: 1, waitsFor: "stub" });
		assert.match((await ext.callTool("reply", { outcome: "done", ref: "" })).content[0].text, /w1/);
		registryOf().removeWaiter("w1");
	});

	test("reply called with other tools in the same message returns an error result and does not end the turn", async () => {
		const ext = await delegate("reader");
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "toolCall", name: "read" }, { type: "toolCall", name: "reply" }] } });
		const result = await ext.callTool("reply", { outcome: "done", ref: "" });
		assert.deepEqual([result.isError, result.terminate], [true, undefined]);
		assert.match(result.content[0].text, /alone/);
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "toolCall", name: "reply" }] } });
		assert.equal((await ext.callTool("reply", { outcome: "done", ref: "" })).terminate, true);
	});

	test("reply strips a leading Verdict: prefix, in any case, from the verdict before the schema check", async () => {
		const ext = await delegate("reader");
		const prepare = ext.tools.reply.prepareArguments;
		const args = { outcome: "done", ref: "", verdict: "Verdict: FINDINGS" };
		assert.equal(prepare(args).verdict, "FINDINGS");
		assert.equal(prepare({ ...args, verdict: "verdict:CLEAN" }).verdict, "CLEAN");
		assert.equal(prepare({ ...args, verdict: "CLEAN" }).verdict, "CLEAN");
		assert.deepEqual(prepare({ outcome: "done", ref: "" }), { outcome: "done", ref: "" });
	});

	test("reply with verdict FINDINGS and no findings returns an error result and does not end the turn", async () => {
		const ext = await delegate("reader");
		const result = await ext.callTool("reply", { outcome: "done", ref: "", verdict: "FINDINGS", text: "a bug" });
		assert.deepEqual([result.isError, result.terminate], [true, undefined]);
		assert.match(result.content[0].text, /`findings` field/);
		assert.match(result.content[0].text, /not in the text/);
		const finding = { severity: "high", location: "a.ts:1", text: "a bug" };
		assert.equal((await ext.callTool("reply", { outcome: "done", ref: "", verdict: "FINDINGS", findings: [finding] })).terminate, true);
	});

	test("reply rejects a denied entry for a block that says it is not a permission denial", async () => {
		const ext = await delegate("writer");
		const block = "Run the skill. This block is not a permission denial: run it yourself.";
		const result = await ext.callTool("reply", { outcome: "blocked-on-user", ref: "", denied: [block] });
		assert.deepEqual([result.isError, result.terminate], [true, undefined]);
		assert.match(result.content[0].text, /Follow the remedy/);
		assert.equal((await ext.callTool("reply", { outcome: "blocked-on-user", ref: "", denied: ["Denied by policy"] })).terminate, true);
	});

	test("reply rejects a denied entry that quotes only the start of the pr-review block", async () => {
		const ext = await delegate("writer");
		const result = await ext.callTool("reply", { outcome: "blocked-on-user", ref: "", denied: ["MUST run the pr-review skill on the current diff before git push."] });
		assert.deepEqual([result.isError, result.terminate], [true, undefined]);
	});

	test("reply rejects a denied entry that quotes the opener of the pr-review block", async () => {
		const ext = await delegate("writer");
		const result = await ext.callTool("reply", { outcome: "blocked-on-user", ref: "", denied: ["Blocked step: `git push`. Nothing ran. Not a permission denial."] });
		assert.deepEqual([result.isError, result.terminate], [true, undefined]);
	});

	test("a delegate whose last text has a valid OUTCOME line is not nudged", async () => {
		const ext = await delegate("writer");
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "OUTCOME done ref:pr-1" }] } });
		assert.equal(await settle(ext), undefined);
		await ext.fire("input", { text: "next" });
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "OUTCOME maybe ref:x" }] } });
		assert.equal((await settle(ext)).continue, true);
	});

	test("a delegate that called reply is not nudged", async () => {
		const ext = await delegate("reader");
		await ext.fire("tool_result", { toolName: "reply", isError: false });
		assert.equal(await settle(ext), undefined);
	});
});

describe("replyText", () => {
	test("renders the typed fields as an OUTCOME reply", () => {
		const reply = {
			outcome: "found-it" as const,
			ref: "rc-1",
			notify: true,
			verdict: "FINDINGS" as const,
			findings: [{ severity: "high", location: "a.ts:3", text: "off by one" }],
			asks: ["Which branch?\nmain or dev"],
			denied: ["no access"],
			text: "body",
		};
		assert.equal(replyText(reply), 'OUTCOME found-it notify ref:rc-1\nVerdict: FINDINGS\n- high a.ts:3: off by one\nASK: Which branch? main or dev\nDENIED: "no access"\nbody');
		assert.equal(replyText({ outcome: "done", ref: "" }), "OUTCOME done ref:");
		assert.equal(
			replyText({ outcome: "done", ref: "", asks: [{ text: "Approve the PR?", audience: "user" }, { text: "Rename the helper?", audience: "lead" }] }),
			"OUTCOME done ref:\nASK: Approve the PR?\nLEAD-ASK: Rename the helper?",
		);
	});
});
