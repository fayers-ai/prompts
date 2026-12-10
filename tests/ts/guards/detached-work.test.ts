// Fails when a pi extension starts detached work (an unawaited promise, a timer or a watcher callback) that uses pi or ctx outside `detach`, as that work can end after a reload and throw on the stale pi or ctx.
import assert from "node:assert/strict";
import fs from "node:fs";
import { dirname, join, posix } from "node:path";
import { test } from "node:test";

const EXTENSIONS_DIR = join(import.meta.dirname, "../../../src/llm_prompts/prompts/pi/extensions");
const sources = fs.readdirSync(EXTENSIONS_DIR, { recursive: true, encoding: "utf8" }).filter((name) => /\.[jt]s$/.test(name) && !name.endsWith(".d.ts"));

/** Comments blanked to spaces, keeping each offset. */
const codeOnly = (source: string) => source.replace(/\/\*[\s\S]*?\*\/|(?<![:\\"'])\/\/[^\n]*/g, (part) => part.replace(/[^\n]/g, " "));

const DETACHED_START = /(?<!\breturn\s+)\bvoid\s+(?=[\w$])|\b(?:setTimeout|setInterval|setImmediate|queueMicrotask|watch)\(|(?<!\bpi(?:\.events)?)\.(?:on|once)\(/g;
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

const BOUND_FROM_PI_OR_CTX = new RegExp(String.raw`\b(?:const|let)\s+(?:([\w$]+)|\{([^}]*)\})\s*=\s*(?:pi|ctx)\b(?!\s*\()|(?<![=!<>.\w$])([\w$]+)\s*=\s*(?:pi|ctx)\b(?![\w$.(])`, "g");

/** Names the code binds from pi or ctx, such as `const c = ctx`, `const m = ctx.model` or `const { ui } = pi`, plus pi and ctx. */
function piOrCtxNames(code: string) {
	const names = new Set(["pi", "ctx"]);
	for (const match of code.matchAll(BOUND_FROM_PI_OR_CTX)) {
		for (const part of match[2]?.split(",") ?? [match[1] ?? match[3]]) {
			const name = part.split(":").pop()?.split("=")[0].trim();
			if (name) names.add(name);
		}
	}
	return names;
}

/** The body of each function the file imports by name, read from the module its specifier names, relative to the importing file. */
function importedBodies(code: string, from: string, all: Map<string, Map<string, string>>) {
	const bodies = new Map<string, string>();
	for (const match of code.matchAll(/\bimport\s*\{([^}]*)\}\s*from\s*["']([^"']+)["']/g)) {
		const module = all.get(posix.join(dirname(from), match[2]).replace(/\.js$/, ".ts")) ?? new Map<string, string>();
		for (const part of match[1].split(",")) {
			const [name, local = name] = part.trim().split(/\s+as\s+/);
			if (module.has(name)) bodies.set(local, module.get(name) ?? "");
		}
	}
	return bodies;
}

/** Each detached start in source whose work, or a function it names (of the file or imported), uses pi or ctx (or a name bound from them) outside a `detach(...)` call, as a line number. */
function unguardedLines(source: string, all = new Map<string, Map<string, string>>(), from = "a.ts") {
	const code = codeOnly(source);
	const bodies = new Map([...importedBodies(code, from, all), ...functionBodies(code)]);
	const names = [...piOrCtxNames(code)].map((name) => name.replace(/\$/g, "\\$")).join("|");
	const uses = new RegExp(`(?<![.\\w$/-])(?:${names})(?![\\w$-]|\\s*:)`);
	const guarded = [...code.matchAll(/\bdetach\(/g)].map((match) => [match.index, spanEnd(code, match.index + match[0].length, true)]);
	const outsideDetach = guarded.reduce((text, [from, to]) => text.slice(0, from) + " ".repeat(to - from) + text.slice(to), code);
	return [...code.matchAll(DETACHED_START)].flatMap((match) => {
		const start = match.index + match[0].length;
		const span = outsideDetach.slice(start, spanEnd(code, start, match[0].endsWith("("))).replace(new RegExp(`^(?:${names})(?:\\.[\\w$]+)+`), "");
		const work = [span, ...(span.match(/[\w$]+/g) ?? []).map((word) => bodies.get(word) ?? "")].join("\n");
		const inDetach = guarded.some(([from, to]) => from < match.index && match.index < to);
		return uses.test(work) && !inDetach ? [code.slice(0, match.index).split("\n").length] : [];
	});
}

const texts = new Map(sources.map((name) => [name, fs.readFileSync(join(EXTENSIONS_DIR, name), "utf8")]));
const allBodies = new Map(sources.map((name) => [name.replaceAll("\\", "/"), functionBodies(codeOnly(texts.get(name) ?? ""))]));

/** Each detached start in a file that uses pi or ctx outside a `detach(...)` call, as `file:line`. */
const unguarded = (name: string) => unguardedLines(texts.get(name) ?? "", allBodies, name.replaceAll("\\", "/")).map((line) => `${name}:${line}`);

test("detached work in pi extensions uses pi or ctx only inside detach", () => {
	assert.deepEqual(
		sources.flatMap(unguarded),
		[],
		"Wrap each listed timer, watcher callback or unawaited promise in `detach` from core/detached.js, so it drops pi's stale-ctx error after a reload.",
	);
});

test("detached work through a name bound from ctx or pi is caught", () => {
	assert.deepEqual(unguardedLines("const c = ctx;\nsetTimeout(() => c.ui.notify('x'), 1);"), [2]);
	assert.deepEqual(unguardedLines("const { ui: u } = ctx;\nsetTimeout(() => u.notify('x'), 1);"), [2]);
	assert.deepEqual(unguardedLines("const c = ctx;\nsetTimeout(() => detach(() => c.ui.notify('x')), 1);"), []);
	assert.deepEqual(unguardedLines("let c;\nc = ctx;\nsetTimeout(() => c.ui.notify('x'), 1);"), [3]);
	assert.deepEqual(unguardedLines("let c;\nif (c === ctx) {}\nsetTimeout(() => c.ui.notify('x'), 1);"), []);
});

test("detached work through a function imported from another module is caught", () => {
	const all = new Map([
		["a.ts", functionBodies("function late() { ctx.ui.notify('x'); }")],
		["b.ts", functionBodies("function late() { return 1; }")],
	]);
	assert.deepEqual(unguardedLines('import { late } from "./a.js";\nsetTimeout(late, 1);', all), [2]);
	assert.deepEqual(unguardedLines('import { late as l } from "./a.js";\nsetTimeout(l, 1);', all), [2]);
	assert.deepEqual(unguardedLines('import { late } from "./b.js";\nsetTimeout(late, 1);', all), []);
	assert.deepEqual(unguardedLines('import { late } from "../a.js";\nsetTimeout(late, 1);', all, "x/c.ts"), [2]);
	assert.deepEqual(unguardedLines('import { late } from "./a.js";\nsetTimeout(() => detach(late), 1);', all), []);
	assert.deepEqual(unguardedLines("setTimeout(late, 1);", all), []);
});
