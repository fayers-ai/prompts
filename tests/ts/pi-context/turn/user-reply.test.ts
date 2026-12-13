import assert from "node:assert/strict";
import { test } from "node:test";
import { loadExtension, useEnv } from "../../helpers.ts";

useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_HEADLESS: undefined });

const setup = async () => {
	const ext = await loadExtension("pi-context/index", { ctx: { hasUI: true } });
	const say = (text: string) => ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text }] } });
	const settle = () => ext.fire("agent_before_settle", { outcome: "completed", entries: [], continue: false });
	const start = async (messageType: "user" | "custom", text = "hello") => {
		if (messageType === "user") await ext.fire("input", { text, source: "interactive" });
		await ext.fire("before_agent_start", { messageType, prompt: text, systemPrompt: "", systemPromptOptions: { skills: [], contextFiles: [], cwd: process.cwd() } });
	};
	return { ext, say, settle, start };
};

test("a turn that answers a user message ends only after reply text, while a turn with no user message may end silently", async () => {
	const { say, settle, start } = await setup();
	await start("user");
	const asked = await settle();
	assert.equal(asked.continue, true);
	assert.match(asked.entries[0].content, /reply/);
	assert.equal(await settle(), undefined);

	await start("user");
	await say("Done.");
	assert.equal(await settle(), undefined);

	await start("custom");
	assert.equal(await settle(), undefined);
});
