import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension, useEnv } from "../../helpers.ts";

describe("inline-work guard exemptions", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });
	const main = () => loadExtension("pi-context/index", { pi: { getSettings: () => ({}), activeTools: ["fork"] }, ctx: { cwd: "/repo" } });
	type Ext = Awaited<ReturnType<typeof main>>;
	let id = 0;
	const call = async (ext: Ext, toolName: string, input: Record<string, unknown> = {}) => {
		const toolCallId = `w${id++}`;
		const result = (await ext.fire("tool_call", { toolName, toolCallId, input })) as { block?: boolean; reason?: string } | undefined;
		await ext.fire("tool_execution_end", { toolName, toolCallId, isError: Boolean(result?.block) });
		return result;
	};
	const blocked = async (ext: Ext, toolName: string, input: Record<string, unknown> = {}) => Boolean((await call(ext, toolName, input))?.block);
	const work = async (ext: Ext) => {
		for (let index = 0; index < 3; index++) assert.equal(await blocked(ext, "bash", { command: `ls ${index}` }), false);
	};

	test("does not count a read of a path an earlier tool result or user message named", async () => {
		const ext = await main();
		await ext.fire("input", { text: "check docs/plan.md please", source: "interactive" });
		await ext.fire("input", { text: "next", source: "interactive" });
		await ext.fire("tool_result", { toolName: "bash", toolCallId: "t1", content: [{ type: "text", text: "src/x/roles.ts:302:export function f() {}" }], isError: false });
		await work(ext);
		assert.equal(await blocked(ext, "read", { path: "/repo/src/x/roles.ts" }), false);
		assert.equal(await blocked(ext, "read", { path: "docs/plan.md" }), false);
		assert.equal(await blocked(ext, "read", { path: "src/x/other.ts" }), true);
	});

	test("forgets named paths when the work count resets", async () => {
		const ext = await main();
		await ext.fire("input", { text: "check docs/plan.md please", source: "interactive" });
		await call(ext, "fork");
		await work(ext);
		assert.equal(await blocked(ext, "read", { path: "docs/plan.md" }), true);
	});

	test("does not count file writes placed before an exempt command", async () => {
		const ext = await main();
		await work(ext);
		for (const command of ["cat > body.md <<'EOF'\na; b | c\nEOF\ngh pr edit 1 --body-file body.md", "echo x > a.txt && printf 'y' >> a.txt && git push"]) assert.equal(await blocked(ext, "bash", { command }), false, command);
		for (const command of ["gh pr view 1 && cat > f <<'EOF'\nx\nEOF", "cat > f <<'EOF'\nx\nEOF", "echo $(rm -r x) > f && gh pr view 1", "cat <(rm -r x) > f && gh pr view 1", "cat a > f && rm -r x && gh pr view 1"]) assert.equal(await blocked(ext, "bash", { command }), true, command);
	});

	test("the block says nothing in the call ran", async () => {
		const ext = await main();
		await work(ext);
		const reason = (await call(ext, "bash", { command: "pwd" }))?.reason ?? "";
		assert.match(reason, /Nothing in this call ran\./);
		assert.match(reason, /^3 work calls ran inline since the last fork or checkpoint rewind\. Nothing in this call ran\. /);
	});
});
