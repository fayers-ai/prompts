import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, test } from "node:test";
import { loadExtension, useEnv } from "../helpers.ts";

const result = { toolCallId: "c", toolName: "bash", input: {}, content: [{ type: "text", text: "out" }], isError: false };

function agentDir() {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stale-ext-"));
	fs.mkdirSync(path.join(dir, "extensions", "sub"), { recursive: true });
	fs.writeFileSync(path.join(dir, "extensions", "a.ts"), "a");
	fs.writeFileSync(path.join(dir, "extensions", "sub", "index.ts"), "b");
	return dir;
}

const later = (file: string) => fs.utimesSync(file, new Date(), new Date(Date.now() + 10_000));

describe("stale extensions", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("notes once, on the next tool result, that an installed extension changed", async () => {
		const dir = agentDir();
		const ext = await loadExtension("stale-extensions/index", { agentDir: dir });
		await ext.fire("turn_end", {});
		assert.equal(await ext.fire("tool_result", result), undefined);
		fs.writeFileSync(path.join(dir, "extensions", "sub", "index.ts"), "changed");
		later(path.join(dir, "extensions", "sub", "index.ts"));
		await ext.fire("turn_end", {});
		const out = await ext.fire("tool_result", result);
		assert.match(out.content[1].text, /^\[extensions\] .*\(sub\/index\.ts\)\. .*Only a session already running needs a reload.*reload_now/);
		await ext.fire("turn_end", {});
		assert.equal(await ext.fire("tool_result", result), undefined);
	});

	test("ignores a rewrite with the same content, and notes at the next run start when the turn had no tool call", async () => {
		const dir = agentDir();
		const ext = await loadExtension("stale-extensions/index", { agentDir: dir });
		later(path.join(dir, "extensions", "a.ts"));
		await ext.fire("turn_end", {});
		assert.equal(await ext.fire("before_agent_start", { prompt: "next" }), undefined);
		fs.writeFileSync(path.join(dir, "extensions", "new.ts"), "c");
		await ext.fire("turn_end", {});
		const out = await ext.fire("before_agent_start", { prompt: "next" });
		assert.match(out.message.content, /\(new\.ts\)/);
		assert.equal(await ext.fire("tool_result", result), undefined);
	});

	test("notes a removed extension file", async () => {
		const dir = agentDir();
		const ext = await loadExtension("stale-extensions/index", { agentDir: dir });
		fs.rmSync(path.join(dir, "extensions", "a.ts"));
		await ext.fire("turn_end", {});
		const out = await ext.fire("tool_result", result);
		assert.match(out.content[1].text, /\(a\.ts\)/);
	});

	test("ignores files an extension writes at runtime, such as logs", async () => {
		const dir = agentDir();
		const ext = await loadExtension("stale-extensions/index", { agentDir: dir });
		fs.mkdirSync(path.join(dir, "extensions", "sub", "logs"));
		fs.writeFileSync(path.join(dir, "extensions", "sub", "logs", "review.jsonl"), "{}\n");
		fs.writeFileSync(path.join(dir, "extensions", "sub", "state.log"), "x");
		await ext.fire("turn_end", {});
		assert.equal(await ext.fire("tool_result", result), undefined);
	});

	test("watches a symlinked extension directory", async () => {
		const dir = agentDir();
		const target = fs.mkdtempSync(path.join(os.tmpdir(), "stale-ext-link-"));
		fs.writeFileSync(path.join(target, "index.ts"), "x");
		fs.symlinkSync(target, path.join(dir, "extensions", "linked"));
		const ext = await loadExtension("stale-extensions/index", { agentDir: dir });
		fs.writeFileSync(path.join(target, "index.ts"), "changed");
		later(path.join(target, "index.ts"));
		await ext.fire("turn_end", {});
		const out = await ext.fire("tool_result", result);
		assert.match(out.content[1].text, /\(linked\/index\.ts\)/);
	});

	test("gives a delegate no note", async () => {
		process.env.PI_CONTEXT_CHILD = "handshake.json";
		const dir = agentDir();
		const ext = await loadExtension("stale-extensions/index", { agentDir: dir });
		fs.writeFileSync(path.join(dir, "extensions", "new.ts"), "c");
		await ext.fire("turn_end", {});
		assert.equal(await ext.fire("tool_result", result), undefined);
	});
});
