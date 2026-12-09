import assert from "node:assert/strict";
import fs from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { loadExtension } from "../helpers.ts";

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==", "base64");
const imageModel = { input: ["text", "image"] };

async function setup() {
	const dir = fs.mkdtempSync(join(tmpdir(), "image-paths-"));
	const png = join(dir, "herdr-paste-1.png");
	fs.writeFileSync(png, PNG);
	const ext = await loadExtension("image-paths/index");
	return { dir, png, ext, ctx: ext.makeCtx({ model: imageModel } as any) };
}

test("a pasted local image path reaches the model as an attached image, keeping the text", async () => {
	const { dir, png, ext, ctx } = await setup();
	const text = `look at ${png} and ${join(dir, "missing.png")} please`;
	const result = (await ext.fire("input", { text, source: "interactive" }, ctx)) as any;
	assert.equal(result.action, "transform");
	assert.ok(result.text.startsWith(text));
	assert.equal(result.images.length, 1);
	assert.equal(result.images[0].type, "image");
	assert.match(result.images[0].mimeType, /^image\//);
	assert.ok(result.images[0].data.length > 0);
});

test("nothing is attached for a model without image input or for extension messages", async () => {
	const { png, ext, ctx } = await setup();
	assert.equal(await ext.fire("input", { text: png, source: "interactive" }, ext.makeCtx({ model: { input: ["text"] } } as any)), undefined);
	assert.equal(await ext.fire("input", { text: png, source: "extension" }, ctx), undefined);
});

test("the TUI hides the attached-image note lines but keeps the user's text", async () => {
	const { png, ext, ctx } = await setup();
	const result = (await ext.fire("input", { text: `look at ${png}`, source: "interactive" }, ctx)) as any;
	assert.ok(result.text.includes("[Attached image:"));
	const show = (markdown: string) => ext.pi.markdownTransformer(markdown, { messageType: "user", isStreaming: false }) as string;
	assert.equal(show(result.text), `look at ${png}`);
	assert.equal(show(`${result.text}\n\n[#u2]`), `look at ${png}\n\n[#u2]`);
	assert.deepEqual(ext.pi.markdownTransformerOptions, { messageTypes: ["user"] });
});
