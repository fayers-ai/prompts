import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { sendNote } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/wake.ts";
import { tempDir } from "../../helpers.ts";
import { load } from "../helpers.ts";

describe("work wake display", () => {
	const send = (wakes: boolean) => {
		const sent: any[][] = [];
		sendNote({ sendMessage: (...args: unknown[]) => void sent.push(args) } as any, { customType: "work-links", content: "PR 5 merged\nmore detail", display: false }, wakes);
		return sent[0];
	};

	test("a note that starts a turn shows in chat, a context-only note stays hidden", () => {
		assert.equal(send(true)[0].display, true);
		assert.equal(send(false)[0].display, false);
	});

	test("the shown note renders as its first line, for a live or restored message", async () => {
		const { ext } = await load(2, tempDir("work-agent"), {});
		const renderer = ext.pi.renderers["work-links"];
		assert.ok(renderer, "work-links renderer registered");
		const theme = { fg: (_color: string, text: string) => text };
		const lines = renderer({ ...send(true)[0] }, { expanded: false }, theme).render(80).join("\n");
		assert.match(lines, /PR 5 merged/);
		assert.doesNotMatch(lines, /more detail/);
	});
});
