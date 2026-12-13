import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../../mod-helpers.ts";

/** One session of the mod: `type` submits a typed prompt and returns its context, `draw` renders an assistant block and returns the text it shows. */
async function session() {
	const mod = await loadMod("index.js");
	const $ = { ui: { invalidate: async () => {} } };
	const first = async (results: unknown[]) => (await Promise.all(results))[0] as { text?: string; context?: string[]; props?: { text: string } };
	return {
		type: async (text: string) =>
			(await first(mod.fire("prompt.submit", $, { text, origin: { kind: "composer" }, wait: false }))).context ?? [],
		draw: async (text: string, isFirstOfReply = true) => ((await Promise.all(mod.fire("ui.render", $, { component: "AssistantMessage", props: { text, isFirstOfReply } }))).at(-1) as { props?: { text: string } } | undefined)?.props?.text,
	};
}

test("the first reply of a typed prompt's turn shows a one-line quote of that prompt, once", async () => {
	const s = await session();
	assert.ok((await s.type("why does   the\nbuild fail?")).includes("[#u1]"));
	assert.equal(await s.draw("It fails because..."), "> why does the build fail?\n\nIt fails because...");
	assert.equal(await s.draw("It fails because... the cache"), "> why does the build fail?\n\nIt fails because... the cache");
	assert.equal(await s.draw("Fixed it."), "Fixed it.");
	assert.equal(await s.draw("It fails because... the cache"), "> why does the build fail?\n\nIt fails because... the cache");
	await s.type("again");
	assert.equal(await s.draw("Fixed it."), "Fixed it.");
	assert.equal(await s.draw("It"), "> again\n\nIt");
	assert.equal(await s.draw("It fails"), "> again\n\nIt fails");
});

test("a `> #uN` line shows the quote of user message N, or nothing when no message has that id", async () => {
	const s = await session();
	await s.type("first ask");
	await s.draw("Done.");
	await s.type("second ask");
	assert.equal(await s.draw("x\n> #u1\nAbout that.\n> #u9\n```\n> #u1\n```", false), "x\n> first ask\nAbout that.\n```\n> #u1\n```");
	assert.equal(await s.draw("> #u1\n\nAbout the first.", false), "> first ask\n\nAbout the first.");
});

test("a marker with the answer on its line shows the quote then the answer as plain text", async () => {
	const s = await session();
	await s.type("first ask");
	await s.draw("Done.");
	await s.type("second ask");
	assert.equal(await s.draw("> #u1 About that.", false), "> first ask\n\nAbout that.");
	assert.equal(await s.draw("\u{1F6F0}\uFE0F > #u1 About that.", false), "> first ask\n\n\u{1F6F0}\uFE0F About that.");
});

test("a marker alone on its line after a leading emoji shows the quote then the emoji", async () => {
	const s = await session();
	await s.type("first ask");
	await s.draw("Done.");
	await s.type("second ask");
	assert.equal(await s.draw("\u{1F6F0}\uFE0F > #u1\nAbout that.", false), "> first ask\n\u{1F6F0}\uFE0F\nAbout that.");
	assert.equal(await s.draw("\u{1F6F0}\uFE0F > #u9\nAbout that.", false), "\u{1F6F0}\uFE0F\nAbout that.");
});

test("a message id written elsewhere in a reply is hidden, except in code", async () => {
	const s = await session();
	await s.type("first ask");
	assert.equal(await s.draw("Fixed (#u1), see [#u1] and per #u1.\n\n`#u1`\n\n```\n#u1\n```", false), "Fixed, see and per.\n\n`#u1`\n\n```\n#u1\n```");
});
