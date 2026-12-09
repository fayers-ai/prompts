// Fails when a pi extension starts detached work (an unawaited promise, a timer or a watcher callback) that uses pi or ctx outside `detach`, as that work can end after a reload and throw on the stale pi or ctx.
import assert from "node:assert/strict";
import fs from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const EXTENSIONS_DIR = join(import.meta.dirname, "../../../src/llm_prompts/prompts/pi/extensions");
const sources = fs.readdirSync(EXTENSIONS_DIR, { recursive: true, encoding: "utf8" }).filter((name) => /\.[jt]s$/.test(name) && !name.endsWith(".d.ts"));

/** Comments blanked to spaces, keeping each offset. */
const codeOnly = (source: string) => source.replace(/\/\*[\s\S]*?\*\/|(?<![:\\"'])\/\/[^\n]*/g, (part) => part.replace(/[^\n]/g, " "));

const DETACHED_START = /(?<!\breturn\s+)\bvoid\s+(?=[\w$])|\b(?:setTimeout|setInterval|setImmediate|queueMicrotask|watch)\(|(?<!\bpi(?:\.events)?)\.(?:on|once)\(/g;
const USES_PI_OR_CTX = /(?<![.\w$/-])(?:pi|ctx)(?![\w$-]|\s*:)/;
const OPEN = "([{";
const CLOSE = ")]}";

/** The end of the call whose `(` ends at `start`, or of the expression after `void`: its matching `)`, or the end of its statement. */
function spanEnd(code: string, start: number, call: boolean) {
	let depth = call ? 1 : 0;
	for (let at = start; at < code.length; at++) {
		const char = code[at];
		if (OPEN.includes(char)) depth++;
		else if (CLOSE.includes(char) && --depth <= 0 && (call || depth < 0)) return at;
		else if (!call && depth === 0 && (char === ";" || char === "," || (char === "\n" && !/^\s*[.?]/.test(code.slice(at + 1, at + 80))))) return at;
	}
	return code.length;
}

/** The body of each function the file declares, by name. */
function functionBodies(code: string) {
	const bodies = new Map<string, string>();
	for (const match of code.matchAll(/\bfunction\s+([\w$]+)\s*\(|\b(?:const|let)\s+([\w$]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[\w$]+)\s*(?::[^=]*)?=>/g)) {
		const start = match.index + match[0].length;
		const block = match[1] || /^\s*\{/.test(code.slice(start));
		bodies.set(match[1] ?? match[2], code.slice(start, block ? spanEnd(code, code.indexOf("{", start) + 1, true) : spanEnd(code, start, false)));
	}
	return bodies;
}

/** Each detached start in a file whose work, or a function of the file it names, uses pi or ctx outside a `detach(...)` call, as `file:line`. */
function unguarded(name: string) {
	const code = codeOnly(fs.readFileSync(join(EXTENSIONS_DIR, name), "utf8"));
	const bodies = functionBodies(code);
	const guarded = [...code.matchAll(/\bdetach\(/g)].map((match) => [match.index, spanEnd(code, match.index + match[0].length, true)]);
	const outsideDetach = guarded.reduce((text, [from, to]) => text.slice(0, from) + " ".repeat(to - from) + text.slice(to), code);
	return [...code.matchAll(DETACHED_START)].flatMap((match) => {
		const start = match.index + match[0].length;
		const span = outsideDetach.slice(start, spanEnd(code, start, match[0].endsWith("("))).replace(/^(?:pi|ctx)(?:\.[\w$]+)+/, "");
		const work = [span, ...(span.match(/[\w$]+/g) ?? []).map((word) => bodies.get(word) ?? "")].join("\n");
		const inDetach = guarded.some(([from, to]) => from < match.index && match.index < to);
		return USES_PI_OR_CTX.test(work) && !inDetach ? [`${name}:${code.slice(0, match.index).split("\n").length}`] : [];
	});
}

test("detached work in pi extensions uses pi or ctx only inside detach", () => {
	assert.deepEqual(
		sources.flatMap(unguarded),
		[],
		"Wrap each listed timer, watcher callback or unawaited promise in `detach` from core/detached.js, so it drops pi's stale-ctx error after a reload.",
	);
});
