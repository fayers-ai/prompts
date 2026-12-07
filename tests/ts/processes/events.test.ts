import assert from "node:assert/strict";
import { test } from "node:test";
import { loadExtension } from "../helpers.ts";

const event = (customType: string, content = '<process_event process_id="p1">') => ({ role: "custom", customType, content, display: customType === "pi-processes:notification", timestamp: 1 });
const user = { role: "user", content: [{ type: "text", text: "go" }], timestamp: 0 };

async function send(messages: object[]) {
	const ext = await loadExtension("processes/index");
	const [handler] = ext.handlers.context ?? [];
	return ((await handler({ type: "context", messages }, ext.ctx)) as { messages?: object[] } | undefined)?.messages;
}

test("sends each process event once, dropping only a legacy copy whose new copy is present", async () => {
	const kept = event("pi-processes:notification");
	const legacyOnly = event("ad-process:notification", '<process_event process_id="p0">');
	assert.deepEqual(await send([user, legacyOnly, kept, event("ad-process:notification")]), [user, legacyOnly, kept]);
});
