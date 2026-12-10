import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { useEnv } from "../helpers.ts";
import { forwardCall } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { guardSession } from "./guard/session.ts";

describe("inline-work guard in codemode", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("lets a script that starts under the limit run all its calls, and resets the count after a script that called fork", async () => {
		const s = await guardSession();
		await s.work(2);
		const blocks = await s.script([
			["mcp__memory__search_nodes", {}, 0],
			["bash", { command: "ls" }, 300],
			["bash", { command: "pwd" }, 0],
			["fork", {}, 0],
		]);
		assert.deepEqual(blocks, [false, false, false, false]);
		assert.equal(await s.run("bash", { command: "pwd" }), false, "a script that called fork resets the count once its result lands");
	});

	test("gives the full block once per script and a short block to its later calls", async () => {
		const s = await guardSession();
		await s.work(3);
		const reasons: string[] = [];
		const reads = [0, 1, 2, 3].map((n): [string, Record<string, unknown>, number] => ["mcp__web__read", { inputs: [`https://code.example/${n}`] }, 0]);
		assert.deepEqual(await s.script(reads, reasons), [true, true, true, true]);
		assert.match(reasons[0], /^~1K tokens of context grew inline/);
		assert.deepEqual(reasons.slice(1), Array(3).fill("Not run: the inline-work guard blocked this codemode script. checkpoint rewind the finished work, then rerun the script, or fork one reader for it."));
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
