import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../mod-helpers.ts";

test("a reply's long link draws as its label and the file the mod wrote the URL to", async () => {
	const mod = await loadMod("links/long-links.js");
	const written = new Map<string, string>();
	const $ = { env: { get: async () => "/home/u" }, fs: { write: async (file: string, text: string) => void written.set(file, text) }, process: { run: async () => ({ exitCode: 0 }) } };
	const url = `https://example.com/${"a".repeat(2100)}`;
	const props = { text: `See [the doc](${url}) and [short](https://example.com).` };
	const [drawn] = await Promise.all(mod.fire("ui.render", $, { component: "AssistantMessage", props }, async (e) => e));
	const [[file, saved]] = [...written];
	assert.match(file, /^\/home\/u\/\.claude\/long-links\/[0-9a-f]{12}\.url$/);
	assert.equal(saved, url);
	assert.equal((drawn as { props: { text: string } }).props.text, `See the doc (URL in \`${file}\`) and [short](https://example.com).`);
});

test("the mod makes each URL file it writes readable by its owner only", async () => {
	const mod = await loadMod("links/long-links.js");
	const steps: string[] = [];
	const $ = {
		env: { get: async () => "/home/u" },
		fs: { write: async (file: string) => void steps.push(`write ${file}`) },
		process: { run: async (argv: string[]) => (steps.push(argv.join(" ")), { exitCode: 0, stdout: "", stderr: "" }) },
	};
	const props = { text: `[doc](https://example.com/${"b".repeat(2100)})` };
	await Promise.all(mod.fire("ui.render", $, { component: "AssistantMessage", props }, async (e) => e));
	const file = steps[0].slice("write ".length);
	assert.deepEqual(steps, [`write ${file}`, `chmod 600 ${file}`]);
});
