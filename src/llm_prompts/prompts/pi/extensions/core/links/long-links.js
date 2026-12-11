// Shared by the pi extension and the Claude Code mod: finds each markdown link or URL too long for the terminal to open and shows it as its label and the path of a file holding the URL. Keep it free of pi, Claude Code and node: imports.

const MAX_LINK_URL_LENGTH = 2000;

const CODE = String.raw`(?<code>(?<fence>\`{3,}|~{3,})[\s\S]*?(?:\k<fence>|$)|(?<ticks>\`+)(?:(?!\n[ \t]*\n)[\s\S])*?[^\`]\k<ticks>(?!\`))`;
const TITLE = String.raw`(?:\s+(?:"[^"]*"|'[^']*'|\([^()]*\)))?`;
const DEFINITION = String.raw`(?<=^|\n) {0,3}\[(?<name>[^\[\]\n]+)\]:[ \t]*(?:<(?<defAngled>[^<>\n]*)>|(?<defBare>\S+))${TITLE}[ \t]*(?:\n|$)`;
const LABEL = String.raw`\[(?<label>(?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]`;
const DESTINATION = String.raw`(?:<(?<angled>[^<>\n]*)>|(?<bare>(?:[^()\s]|\([^()\s]*\))+))`;
const LINK = String.raw`(?<image>!?)${LABEL}(?:\(\s*${DESTINATION}${TITLE}\s*\)|\[(?<ref>[^\[\]\n]*)\])?`;
const AUTOLINK = String.raw`<(?<autolink>[a-zA-Z][a-zA-Z0-9+.-]*:[^<>\s]*)>`;
const TRAILING_PUNCTUATION = String.raw`[.,:;!?'"*_~]*`;
const BARE_URL = String.raw`(?<url>https?:\/\/(?:[^\s<()]|\([^\s<()]*\))+?)(?=${TRAILING_PUNCTUATION}(?:[\s<)]|$))`;
const ONLY_TRAILING_PUNCTUATION = new RegExp(`^${TRAILING_PUNCTUATION}$`);
const CODE_OR_DEFINITION = new RegExp(`${CODE}|${DEFINITION}`, "g");
const CODE_OR_LINK = new RegExp(`${CODE}|${LINK}|${AUTOLINK}|${BARE_URL}`, "g");

const encoder = new TextEncoder();

/** Whether the URL is too long for the terminal to open. */
export const isLongUrl = (/** @type {string} */ url) => encoder.encode(url).length > MAX_LINK_URL_LENGTH;

const referenceKey = (/** @type {string} */ name) => name.trim().replace(/\s+/g, " ").toLowerCase();

/**
 * The markdown with each link or URL longer than the limit shown as its label and the file `fileFor` gives for its URL.
 * A URL `fileFor` gives no file for stays as it is. Code and images stay as they are.
 * @param {string} markdown
 * @param {(url: string) => string | undefined} fileFor
 * @param {boolean} [isStreaming]
 */
export function shortenLongLinks(markdown, fileFor, isStreaming = false) {
	const longFile = (/** @type {string} */ url) => (isLongUrl(url) ? fileFor(url) : undefined);
	const references = new Map();
	const stillStreaming = (/** @type {string} */ match, /** @type {number} */ offset, /** @type {string} */ all) => isStreaming && ONLY_TRAILING_PUNCTUATION.test(all.slice(offset + match.length));
	const text = markdown.replace(CODE_OR_DEFINITION, (match, ...args) => {
		if (stillStreaming(match, args.at(-3), markdown)) return match;
		const { code, name, defAngled, defBare } = args.at(-1);
		const file = code ? undefined : longFile(defAngled ?? defBare ?? "");
		if (!file) return match;
		references.set(referenceKey(name ?? ""), file);
		return "";
	});
	return text.replace(CODE_OR_LINK, (match, ...args) => {
		if (stillStreaming(match, args.at(-3), text)) return match;
		const { code, image, label, angled, bare, ref, autolink, url } = args.at(-1);
		if (code || image) return match;
		const inline = angled ?? bare ?? autolink ?? url;
		const file = inline === undefined ? references.get(referenceKey(ref || (label ?? ""))) : longFile(inline);
		if (!file) return match;
		const shown = `URL in \`${file}\``;
		return label === undefined ? shown : `${label} (${shown})`;
	});
}
