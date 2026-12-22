import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

/** One drawn session of the AFK and tool-hiding hooks, recording the messages it appends and drawing its status line. */
async function session() {
	const state = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "afk-mode-")));
	afterAll(() => fs.rmSync(state, { recursive: true }));
	const mod = await loadMod("afk/mode.js", "hide-tools.js");
	const { submitAfk } = await import(pathToFileURL(path.join(mod.plugin, "hooks/afk/mode.js")).href);
	const appended: { message: { content: { text: string }[] } }[] = [];
	const $ = {
		session: { id: () => "s1", append: async (m: (typeof appended)[number]) => appended.push(m), surface: async () => ({ id: "tui" }) },
		ui: { invalidate: () => {} },
		process: { hookEnv: () => ({ CLAUDE_PID: "4242" }), run: async () => ({}) },
		env: { get: (name: string) => (name === "XDG_STATE_HOME" ? state : undefined) },
		fs: { write: async () => {}, remove: async () => {} },
	};
	const fire = async (event: string, payload: object, next?: (e: any) => any) =>
		event === "prompt.submit" ? submitAfk($, payload) : (await Promise.all(mod.fire(event, $, payload, next)))[0];
	const status = async () => (await fire("ui.render", { component: "StatusLine", props: { text: "usage" } })).props.text;
	const offered = async (tool: string) => (await fire("tool.offer", { tool }, async () => ({ isOffered: true }))).isOffered;
	return { fire, status, offered, appended };
}

test("the afk skill marks the session AFK until /back, which sends the handover notice", async () => {
	const s = await session();
	assert.equal(await s.status(), "usage");
	assert.equal(await s.offered("AskUserQuestion"), true);
	await s.fire("prompt.submit", { text: "/afk back at nine", command: { name: "afk", args: "back at nine" } });
	assert.equal(await s.status(), "usage\nAFK");
	assert.equal(await s.offered("AskUserQuestion"), false);
	assert.equal((await s.fire("command.run", { command: "back", args: "" })).text, "AFK off");
	assert.equal(await s.status(), "usage");
	assert.equal(await s.offered("AskUserQuestion"), true);
	assert.match(s.appended[0].message.content[0].text, /^The user is back\. MUST follow the afk skill's Handover section/);
});
