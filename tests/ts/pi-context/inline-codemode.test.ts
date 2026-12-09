import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { useEnv } from "../helpers.ts";
import { forwardCall } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { guardSession } from "./guard/session.ts";

describe("inline-work guard in codemode", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("checks a codemode script's own calls, counting their results as they land, and does not block a delegate's forwarded call", async () => {
		const s = await guardSession();
		await s.work(2);
		const blocks = await s.script([
			["mcp__memory__search_nodes", {}, 0],
			["bash", { command: "ls" }, 300],
			["bash", { command: "pwd" }, 0],
			["fork", {}, 0],
		]);
		assert.deepEqual(blocks, [false, false, true, false]);
		assert.equal(await s.run("bash", { command: "pwd" }), false, "a script that called fork resets the count once its result lands");
	});

	test("does not block a delegate's forwarded call or a nested call outside a script", async () => {
		const s = await guardSession();
		await s.work(3);
		await s.ext.fire("tool_call", { toolName: "codemode", toolCallId: "cm1", input: {} });
		const nested = async (n: number) => Boolean(((await s.ext.fire("tool_call", { toolName: "mcp__semble__search", toolCallId: `cm1/${n}`, parentToolCallId: "cm1", input: { q: n } })) as { block?: boolean } | undefined)?.block);
		assert.equal(await forwardCall("cm1", "mcp__semble__search", { q: 1 }, () => nested(1)), false);
		assert.equal(await nested(2), true);
		assert.equal(Boolean(((await s.ext.fire("tool_call", { toolName: "bash", toolCallId: "x/1", parentToolCallId: "x", input: { command: "ls" } })) as { block?: boolean } | undefined)?.block), false);
	});
});
