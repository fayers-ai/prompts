import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { useEnv } from "../../helpers.ts";
import { guardSession } from "./session.ts";

describe("inline-work guard exemptions", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("does not block a read of a path an earlier tool result or user message named", async () => {
		const s = await guardSession();
		await s.ext.fire("input", { text: "check docs/plan.md please", source: "interactive" });
		await s.ext.fire("input", { text: "next", source: "interactive" });
		await s.ext.fire("tool_result", { toolName: "bash", toolCallId: "t1", content: [{ type: "text", text: "src/x/roles.ts:302:export function f() {}" }], isError: false });
		await s.work(3);
		assert.equal(await s.run("read", { path: "/repo/src/x/roles.ts" }), false);
		assert.equal(await s.run("read", { path: "docs/plan.md" }), false);
		assert.equal(await s.run("read", { path: "src/x/other.ts" }), true);
	});

	test("forgets named paths when the count resets", async () => {
		const s = await guardSession();
		await s.ext.fire("input", { text: "check docs/plan.md please", source: "interactive" });
		await s.run("fork");
		await s.work(3);
		assert.equal(await s.run("read", { path: "docs/plan.md" }), true);
	});

	test("does not block file writes placed before an exempt command", async () => {
		const s = await guardSession();
		await s.work(3);
		for (const command of ["cat > body.md <<'EOF'\na; b | c\nEOF\ngh pr edit 1 --body-file body.md", "echo x > a.txt && printf 'y' >> a.txt && git push"]) assert.equal(await s.run("bash", { command }), false, command);
		for (const command of ["gh pr view 1 && cat > f <<'EOF'\nx\nEOF", "cat > f <<'EOF'\nx\nEOF", "echo $(rm -r x) > f && gh pr view 1", "cat <(rm -r x) > f && gh pr view 1", "cat a > f && rm -r x && gh pr view 1"]) assert.equal(await s.run("bash", { command }), true, command);
	});

	test("does not block a call on targets an earlier call or the user named, or a result_fetch of a ref a result named", async () => {
		const s = await guardSession();
		const deploy = "mcp__deploy__read";
		const web = "mcp__web__read";
		await s.ext.fire("input", { text: "check https://code.example/reviews/1 please", source: "interactive" });
		assert.deepEqual(await s.script([[deploy, { action: "describe-environment", environmentName: "OrdersService" }, 400], [deploy, { action: "describe-environment-stage", environmentName: "OrdersService", stage: "Prod" }, 400]]), [false, false]);
		await s.run("bash", { command: "cat build.log" }, 0, { content: [{ type: "text", text: `${"x".repeat(4000)} see https://code.example/new [capped: 9000 chars, ref rc-t7; result_fetch]` }] });
		assert.equal(await s.run("bash", { command: "pwd" }), true);
		assert.equal(await s.run(web, { inputs: ["https://code.example/reviews/1"] }), false);
		assert.equal(await s.run("result_fetch", { ref: "rc-t7" }), false);
		assert.deepEqual(await s.script([[deploy, { action: "list-deployments-for-environment-stage", environmentName: "OrdersService", stage: "Prod" }, 0]]), [false]);
		assert.deepEqual(await s.script([[deploy, { action: "describe-environment-stage", environmentName: "OtherService", stage: "Prod" }, 0]]), [true]);
		assert.equal(await s.run(web, { inputs: ["https://code.example/new"] }), true);
		assert.equal(await s.run("result_fetch", { ref: "rc-t8" }), true);
	});

	test("the block says how much grew and that nothing in the call ran", async () => {
		const s = await guardSession();
		await s.work(3);
		const reason = (await s.attempt("bash", { command: "pwd" }))?.reason ?? "";
		assert.match(reason, /^~1K tokens of context grew inline since the last fork or checkpoint rewind\. Nothing in this call ran\. checkpoint rewind the finished work, then retry this call, or fork one reader for the next lookup\. A mark does not reset this\.$/);
	});
});
