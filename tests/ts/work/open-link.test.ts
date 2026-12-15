import assert from "node:assert/strict";
import fs from "node:fs";
import { describe, test } from "node:test";
import { useEnv } from "../helpers.ts";
import { load, storedFile } from "./helpers.ts";

describe("work open link", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	const opened = (ext: { fire: (...args: any[]) => Promise<unknown> }, ctx: unknown, command: string, text: string) => ext.fire("tool_result", { toolName: "bash", toolCallId: "c1", input: { command }, content: [{ type: "text", text }], isError: false }, ctx);
	const linksOf = (agentDir: string, key: string) => JSON.parse(fs.readFileSync(storedFile(agentDir, "s1"), "utf8")).rows.find((row: { key: string }) => row.key === key).links ?? [];

	test("a PR that contribute open opens is linked to the one doing ask", async () => {
		const { work, ext, ctx, agentDir } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		await opened(ext, ctx, "fai-prompts contribute open --repo o/r --closes 5 --why x", "#42: opened as a draft\n");
		assert.deepEqual(linksOf(agentDir, "a").map((link: { ref: string; kind: string }) => `${link.kind} ${link.ref}`), ["pr o/r#42"]);
	});

	const noteOf = (result: unknown) => JSON.stringify(result) ?? "";

	test("a PR left unlinked tells main to start an owner for it", async () => {
		const { work, ext, ctx } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		const result = await opened(ext, ctx, "fai-prompts contribute open --repo o/r --why x", "#42: opened as a draft\n");
		assert.match(noteOf(result), /o\/r#42 has no owner.*fork.*until it merges/);
	});

	test("a linked PR adds no owner note", async () => {
		const { work, ext, ctx } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		assert.doesNotMatch(noteOf(await opened(ext, ctx, "fai-prompts contribute open --repo o/r --why x", "#42: opened as a draft\n")), /no owner/);
	});

	test("with two doing asks the PR stays unlinked, as no ask owns it", async () => {
		const { work, ext, ctx, agentDir } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		await opened(ext, ctx, "fai-prompts contribute open --repo o/r --why x", "#42: opened as a draft\n");
		assert.deepEqual(linksOf(agentDir, "a"), []);
	});
});
