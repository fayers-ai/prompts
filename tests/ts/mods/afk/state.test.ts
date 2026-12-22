import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

/** One session of the AFK hooks over a real state folder, with the session id and Claude Code process id it was given. */
async function session(id: string, claudePid: string) {
	const state = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "afk-state-")));
	afterAll(() => fs.rmSync(state, { recursive: true }));
	const mod = await loadMod("afk/mode.js");
	const { submitAfk } = await import(pathToFileURL(path.join(mod.plugin, "hooks/afk/mode.js")).href);
	const $ = {
		session: { id: () => id, append: async () => {} },
		ui: { invalidate: () => {} },
		process: { hookEnv: () => ({ CLAUDE_PID: claudePid }), run: async (argv: string[]) => spawnSync(argv[0], argv.slice(1), { encoding: "utf8" }) },
		env: { get: (name: string) => (name === "XDG_STATE_HOME" ? state : undefined) },
		fs: { write: async (file: string, text: string) => fs.writeFileSync(file, text), remove: async (file: string) => fs.rmSync(file, { force: true }) },
	};
	const fire = async (event: string, payload: object) => (event === "prompt.submit" ? submitAfk($, payload) : (await Promise.all(mod.fire(event, $, payload)))[0]);
	const dir = path.join(state, "llm-prompts", "afk");
	return { fire, dir, file: path.join(dir, `${id}.pid`) };
}

test("/afk writes the Claude Code process id to the session's AFK file", async () => {
	const s = await session("s1", "4242");
	await s.fire("prompt.submit", { text: "/afk back at nine", command: { name: "afk", args: "back at nine" } });
	assert.equal(fs.readFileSync(s.file, "utf8"), "4242");
});

test("another command writes no AFK file", async () => {
	const s = await session("s1", "4242");
	await s.fire("prompt.submit", { text: "/review", command: { name: "review", args: "" } });
	assert.equal(fs.existsSync(s.dir) ? fs.readdirSync(s.dir).length : 0, 0);
});

test("/back removes the session's AFK file", async () => {
	const s = await session("s1", "4242");
	await s.fire("prompt.submit", { text: "/afk", command: { name: "afk", args: "" } });
	await s.fire("command.run", { command: "back", args: "" });
	assert.equal(fs.existsSync(s.file), false);
});

test("ending the session removes its AFK file", async () => {
	const s = await session("s1", "4242");
	await s.fire("prompt.submit", { text: "/afk", command: { name: "afk", args: "" } });
	await s.fire("session.end", { sessionId: "s1" });
	assert.equal(fs.existsSync(s.file), false);
});
