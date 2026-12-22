import assert from "node:assert/strict";
import { test } from "vitest";
import { forksAgentDir, loadExtension } from "../helpers.ts";

test("an assistant message whose text a transformer empties draws no blank gap", async () => {
	const { AssistantMessageComponent } = await import("@earendil-works/pi-coding-agent");
	const message = { role: "assistant", content: [{ type: "text", text: "x" }] };
	const make = () => new AssistantMessageComponent(message as any, false, undefined, "", 1, [() => ""]);
	assert.equal(make().render(80).length, 1);
	await loadExtension("collapse-turns/index", { agentDir: forksAgentDir({ collapseTurns: true }) });
	assert.deepEqual(make().render(80), []);
});
