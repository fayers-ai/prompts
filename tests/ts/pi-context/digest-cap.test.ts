import "../helpers.ts";
import assert from "node:assert/strict";
import { test } from "node:test";
import { Background } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { ASKS_CHARS_SHOWN, capDigest, DIGEST_CHARS_SHOWN, DIGEST_ENTRIES_SHOWN } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/wake.ts";
import { Registry, type Run } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const fork = (name: string, state: Run["state"] = "done"): Run => ({ id: name, name, role: "reader", state, task: "t", startedAt: 1 });

/** A Background whose session stores its result-cap entries in `stored`, or throws on each when `fail` is set, with `count` finished forks. */
function finished(count: number, { fail = false, reply = (_index: number): string => "OUTCOME done ref:rc", state = (_index: number): Run["state"] => "done" } = {}) {
	const stored: { ref: string; text: string }[] = [];
	const registry = new Registry();
	const appendEntry = (customType: string, data: any) => {
		if (fail) throw new Error("disk full");
		if (customType === "result-cap") stored.push(data);
	};
	const background = new Background({ sendMessage: () => undefined, appendEntry } as any, registry);
	for (let index = 0; index < count; index++) registry.start(fork(`f${index}`, "running"));
	for (let index = 0; index < count; index++) background.finish({ isIdle: () => false } as any, `f${index}`, { state: state(index), outcome: state(index) === "blocked" ? "blocked-on-user" : "done" }, reply(index));
	return { background, registry, stored };
}

test("an older blocked fork's ASK and DENIED lines show before the newest results", () => {
	const { background } = finished(DIGEST_ENTRIES_SHOWN + 1, { state: (index) => (index ? "done" : "blocked"), reply: (index) => (index ? "OUTCOME done ref:rc" : 'OUTCOME blocked-on-user ref:rc\nASK: pick A or B?\nDENIED: "no push"\nlong report') });
	const content = background.digestMessage()!.content;
	assert.ok(content.indexOf("ASK: pick A or B?") < content.indexOf("[fork f1 done]"));
	assert.match(content, /DENIED: "no push"/);
});

test("blocked forks whose asks do not fit the digest are named", () => {
	const ask = `ASK: ${"x".repeat(DIGEST_CHARS_SHOWN / 4)}`;
	const { background } = finished(DIGEST_ENTRIES_SHOWN * 2 + 1, { state: (index) => (index < DIGEST_ENTRIES_SHOWN * 2 ? "blocked" : "done"), reply: (index) => (index < DIGEST_ENTRIES_SHOWN * 2 ? `OUTCOME blocked-on-user ref:rc\n${ask}` : "OUTCOME done ref:rc") });
	const content = background.digestMessage()!.content;
	assert.ok(content.length < DIGEST_CHARS_SHOWN * 3);
	assert.match(content, new RegExp(`asks are not shown in full: [^\\]]*\\bf${DIGEST_ENTRIES_SHOWN},`));
});

test("a blocked fork's clipped asks are marked and named", () => {
	const kept: Record<string, string> = {};
	const runs = [fork("b", "blocked"), ...Array.from({ length: DIGEST_ENTRIES_SHOWN }, (_, index) => fork(`f${index}`))];
	const textOf = (run: Run) => (run.name === "b" ? `[fork b blocked]\nASK: ${"x".repeat(ASKS_CHARS_SHOWN)}\nDENIED: "no push"` : `[fork ${run.name} done]`);
	const content = capDigest(runs, textOf, (ref, text) => (kept[ref] = text)).lines.join("\n");
	const [ref] = Object.keys(kept);
	assert.ok(content.includes(`[clipped, full: result_fetch ${ref}]`));
	assert.match(content, /asks are not shown in full: b\]/);
});

test("results the session could not store stay unread for the next digest", () => {
	const { background, registry } = finished(DIGEST_ENTRIES_SHOWN + 1, { fail: true });
	background.digestMessage();
	background.settle(false);
	assert.ok(registry.get("f0")?.unread);
	assert.match(background.digestMessage()!.content, /\[fork f0 done\]/);
});

test("a digest of many results shows the newest and keeps the rest for result_fetch", () => {
	const { background, stored } = finished(DIGEST_ENTRIES_SHOWN + 1);
	const content = background.digestMessage()!.content;
	const [kept] = stored;
	assert.match(content, /\[fork f1 done\]/);
	assert.doesNotMatch(content, /\[fork f0 done\]/);
	assert.match(kept.text, /\[fork f0 done\]/);
	assert.ok(content.includes(`result_fetch ${kept.ref}`));
});

test("a result longer than the digest shows a preview and keeps the full text for result_fetch", () => {
	const kept: Record<string, string> = {};
	const huge = "x".repeat(DIGEST_CHARS_SHOWN * 2);
	const content = capDigest([fork("a")], () => huge, (ref, text) => (kept[ref] = text)).lines.join("\n");
	const [ref] = Object.keys(kept);
	assert.ok(content.length < huge.length);
	assert.ok(content.includes(`result_fetch ${ref}`));
	assert.equal(kept[ref], huge);
});

test("each capped digest keeps its results under its own ref", () => {
	const refs: string[] = [];
	for (let index = 0; index < 2; index++) capDigest(Array.from({ length: DIGEST_ENTRIES_SHOWN + 1 }, (_, run) => fork(`f${run}`)), () => "line", (ref) => refs.push(ref));
	assert.notEqual(refs[0], refs[1]);
});
