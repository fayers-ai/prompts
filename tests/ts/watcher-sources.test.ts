import assert from "node:assert/strict";
import { describe, test, vi } from "vitest";
import { knownWork, registerSource, sourceNotes, watcherRegistry } from "../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
import { eventually, forksAgentDir, loadExtension } from "./helpers.ts";

const custom = (entries: object[]) => watcherRegistry((key) => (key === "watchers" ? entries : undefined)).slice(-entries.length);
const flags = { a: "b" };

describe("watcher context sources", () => {
	test("a call gets the Known work of the sources its watchers name, and an unregistered name is reported", async () => {
		registerSource("issues", async (delta: string) => `issue for ${delta}`);
		const [watcher] = custom([{ name: "w", flags, context: ["issues", "nope"] }]);
		assert.equal(await knownWork([watcher], "turn"), "\n\nKnown work:\nissue for turn");
		assert.deepEqual(sourceNotes(watcher), ["- no context source registered for nope"]);
		assert.equal(await knownWork(custom([{ name: "x", flags }]), "turn"), "");
	});

	test("a failing or slow source gives empty text and a long one is cut", async (t) => {
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
		t.onTestFinished(() => void vi.useRealTimers());
		registerSource("broken", async () => Promise.reject(new Error("boom")));
		registerSource("slow", () => new Promise<string>(() => {}));
		registerSource("long", async () => "x".repeat(100_000));
		const run = knownWork(custom([{ name: "w", flags, context: ["broken", "slow", "long"] }]), "turn");
		vi.advanceTimersByTime(300);
		const text = await run;
		assert.ok(text.startsWith("\n\nKnown work:\nxxx") && text.length < 10_000);
		assert.ok(!text.includes("boom"));
	});
});

describe("watcher groups", () => {
	test("an isolated watcher gets its own call, and a shared reply that is not JSON is asked again for each watcher with its findings kept", async () => {
		const model = { provider: "m", id: "1", cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 } };
		const asked: string[] = [];
		const answer = (text: string) => ({ result: async () => ({ role: "assistant", content: [{ type: "text", text }], stopReason: "stop" }) });
		const streamSimple = (_model: unknown, { systemPrompt }: { systemPrompt: string }) => {
			const keys = ["fa", "fb", "fc"].filter((key) => systemPrompt.includes(key));
			asked.push(keys.join("+"));
			return answer(keys.length > 1 ? "not json" : JSON.stringify({ [keys[0]]: { quote: `found ${keys[0]}`, confidence: 1 } }));
		};
		const entries = ["a", "b", "c"].map((name) => ({ name, flags: { [`f${name}`]: "x" }, model: "m/1", isolate: name === "c" }));
		const ext = await loadExtension("failure-watch", { agentDir: forksAgentDir({ watchers: entries }), ctx: { modelRegistry: { find: () => model, streamSimple } } as any });
		await ext.fire("message_end", { message: { role: "user", content: "hi" } }, ext.ctx);
		await ext.fire("agent_before_settle", {}, ext.ctx);
		await eventually(() => ext.pi.sentMessages.length > 0);
		assert.deepEqual(asked.sort(), ["fa", "fa+fb", "fa+fb", "fb", "fc"], "the shared call gets one follow-up before each watcher is asked alone");
		const content = (ext.pi.sentMessages[0][0] as { content: string }).content;
		assert.ok(["found fa", "found fb", "found fc"].every((quote) => content.includes(quote)));
		assert.ok(!content.includes("call failed"));
	});
});
