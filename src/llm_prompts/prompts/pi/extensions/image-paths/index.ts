// Attaches each local image file whose absolute or ~ path a user message names (png, jpg, jpeg, gif, webp) to that message, so the model sees it without a read call. Skips missing files, models without image input and messages from extensions. The TUI hides the `[Attached image: <path>]` lines this adds, since the path is already in the user's text.
import fs from "node:fs/promises";
import { homedir } from "node:os";
import { detectSupportedImageMimeTypeFromFile, resizeImage, type ExtensionAPI } from "@earendil-works/pi-coding-agent";

const MAX_IMAGES = 4;
const MAX_FILE_BYTES = 50 * 1024 * 1024;
const MAX_RAW_BYTES = 4.5 * 1024 * 1024;
const IMAGE_PATH = /(?<![\w/~.-])(?:~\/|\/)[^\s'"`<>()]*\.(?:png|jpe?g|gif|webp)(?!\w|\.\w)/gi;

const NOTE_LINE = /\n*^\[Attached image: [^\n]*\]$/gm;

type Image = { type: "image"; data: string; mimeType: string };

async function load(path: string): Promise<Image | undefined> {
	const file = path.startsWith("~") ? homedir() + path.slice(1) : path;
	try {
		const stat = await fs.stat(file);
		if (!stat.isFile() || stat.size > MAX_FILE_BYTES) return undefined;
		const mimeType = await detectSupportedImageMimeTypeFromFile(file);
		if (!mimeType) return undefined;
		const bytes = await fs.readFile(file);
		const resized = await resizeImage(bytes, mimeType).catch(() => null);
		if (resized) return { type: "image", data: resized.data, mimeType: resized.mimeType };
		return bytes.length <= MAX_RAW_BYTES ? { type: "image", data: bytes.toString("base64"), mimeType } : undefined;
	} catch {
		return undefined;
	}
}

export default function (pi: ExtensionAPI) {
	pi.registerMarkdownTransformer((markdown) => markdown.replace(NOTE_LINE, ""), { messageTypes: ["user"] });
	pi.on("input", async (event, ctx) => {
		if (event.source === "extension" || !ctx.model?.input?.includes("image")) return;
		const paths = [...new Set(event.text.match(IMAGE_PATH) ?? [])].slice(0, MAX_IMAGES);
		const loaded = (await Promise.all(paths.map(async (path) => ({ path, image: await load(path) })))).filter((entry) => entry.image);
		if (!loaded.length) return;
		const note = loaded.map(({ path }) => `[Attached image: ${path}]`).join("\n");
		return { action: "transform", text: `${event.text}\n\n${note}`, images: [...(event.images ?? []), ...loaded.map(({ image }) => image as Image)] };
	});
}
