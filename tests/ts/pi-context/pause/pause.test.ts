import "../../helpers.ts";
import assert from "node:assert/strict";
import { beforeEach, describe, test } from "vitest";
import { registerPause, sendOrHold } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/pause/index.ts";
import { registryOf } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { sendNote } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/wake.ts";
import { resetForks, start } from "../../fork-harness.ts";

describe("pause", () => {
	beforeEach(resetForks);

	test("stops every fork and process in one call, holds wake-ups, and a resume delivers them", async () => {
		const { tools, ctx, background } = await start({ task: "STUB_HANG", name: "hung-a", model: "prov/cheap" });
		const sent: unknown[][] = [];
		const handlers: Record<string, (payload: any) => void> = {};
		const killed: string[] = [];
		const commands: Record<string, any> = {};
		const pi = {
			sendMessage: (...args: unknown[]) => sent.push(args),
			registerTool: (tool: any) => (commands[tool.name] = tool),
			registerCommand: () => undefined,
			on: () => undefined,
			events: {
				emit: (channel: string, payload: any) => {
					if (channel === "processes:request:list") payload.reply([{ id: "p1", name: "server", status: "running" }, { id: "p2", name: "done", status: "success" }]);
					if (channel === "processes:command:kill") {
						killed.push(payload.id);
						payload.reply({ ok: true });
					};
				},
				on: (channel: string, handler: any) => (handlers[channel] = handler),
			},
		} as any;
		registerPause(pi, background);
		const text = (await commands.pause.execute("p", {})).content[0].text;
		assert.match(text, /stopped 1 fork\(s\)/);
		assert.deepEqual(killed, ["p1"]);
		assert.equal(registryOf().live().length, 0);
		assert.equal(registryOf().all().filter((run) => run.state === "cancelled").length, 1);

		sendNote(pi, { customType: "work-links", content: "note", display: false }, true);
		assert.equal(sent.length, 0);
		await assert.rejects(tools.fork.execute("c3", { task: "STUB_REPORT", name: "late", model: "prov/cheap" }, undefined, undefined, ctx), /paused/);

		assert.match((await commands.pause.execute("r", { resume: true })).content[0].text, /delivered 1 held note/);
		assert.equal(sent.length, 1);
		assert.deepEqual((sent[0][1] as { triggerTurn: boolean }).triggerTurn, true);
		await tools.fork.execute("c4", { task: "STUB_REPORT", name: "after", model: "prov/cheap" }, undefined, undefined, ctx);
	});

	test.each(["session_compact", "session_compact_failed"])("holds notes during a compaction and delivers them in order after %s", async (end) => {
		const { background } = await start({ task: "STUB_REPORT", name: "x", model: "prov/cheap" });
		const sent: any[][] = [];
		const on: Record<string, () => void> = {};
		const pi = { sendMessage: (...a: unknown[]) => sent.push(a), registerTool: () => undefined, registerCommand: () => undefined, events: { on: () => undefined, emit: () => undefined }, on: (e: string, h: () => void) => (on[e] = h) } as any;
		registerPause(pi, background);
		on.session_before_compact();
		sendOrHold(pi, { customType: "a", content: "1", display: false });
		sendOrHold(pi, { customType: "a", content: "2", display: false }, { triggerTurn: true });
		assert.equal(sent.length, 0);
		on[end]();
		assert.deepEqual(sent.map((m) => m[0].content), ["1", "2"]);
		sendOrHold(pi, { customType: "a", content: "3", display: false });
		assert.equal(sent.length, 3);
	});

	test("drops a note to a pi that a reload made stale, and still throws any other error", () => {
		const failing = (message: string) => ({ sendMessage: () => {
			throw new Error(message);
		} }) as any;
		assert.doesNotThrow(() => sendOrHold(failing("This extension ctx is stale after session replacement or reload."), { customType: "a", content: "x", display: false }));
		assert.throws(() => sendOrHold(failing("boom"), { customType: "a", content: "x", display: false }), /boom/);
	});

	test.each([["This extension ctx is stale after session replacement or reload.", false], ["boom", true]])("a flush drops a held note to a pi a reload made stale, and still throws any other error (%s)", async (error, throws) => {
		const { background } = await start({ task: "STUB_REPORT", name: "x", model: "prov/cheap" });
		const on: Record<string, () => void> = {};
		const pi = { sendMessage: () => {
			throw new Error(error);
		}, registerTool: () => undefined, registerCommand: () => undefined, events: { on: () => undefined, emit: () => undefined }, on: (e: string, h: () => void) => (on[e] = h) } as any;
		registerPause(pi, background);
		on.session_before_compact();
		sendOrHold(pi, { customType: "a", content: "1", display: false });
		if (throws) assert.throws(() => on.session_compact(), /boom/);
		else assert.doesNotThrow(() => on.session_compact());
	});
});
