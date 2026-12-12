// Shows the "Sources:" line of an assistant reply dimmed.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const SOURCES_LINE = /^(Sources:.*)$/gim;

export default function (pi: ExtensionAPI) {
	pi.registerMarkdownTransformer((markdown) => markdown.replace(SOURCES_LINE, "\x1b[2m$1\x1b[22m"), { messageTypes: ["assistant"] });
}
