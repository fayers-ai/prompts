import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension } from "../helpers.ts";

const theme = { fg: (color: string, text: string) => `<${color}>${text}`, bg: (_color: string, text: string) => text } as any;
const options = { expanded: false, outputPad: 0 } as any;
const message = (kind: string, summary = `Process "pr-watch" ${kind}`) => ({ role: "custom", customType: "pi-processes:notification", content: "full event text", display: true, details: { kind, processName: "pr-watch", summary, attention: "turn" } }) as any;

describe("process notification renderer", () => {
	test("a routine event renders as one dim line, and a failure keeps pi's full view", async () => {
		const { pi } = await loadExtension("processes/index");
		const render = (msg: any) => pi.renderers["pi-processes:notification"](msg, options, theme)?.render(80).map((line: string) => line.trimEnd());
		for (const kind of ["log_match", "log_match_suppressed", "success"]) assert.deepEqual(render(message(kind)), [`<dim>Process "pr-watch" ${kind}`]);
		for (const kind of ["failure", "crash", "killed"]) assert.equal(render(message(kind)), undefined);
	});
});
