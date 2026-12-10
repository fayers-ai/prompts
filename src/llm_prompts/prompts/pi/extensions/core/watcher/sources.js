// The watcher context sources: the registry of named sources and the "Known work" block they give. Keep it free of pi imports.
/** @import { Watcher } from "./registry.js" */

export const SOURCE_TIMEOUT_MS = 300;
export const MAX_SOURCE_CHARS = 2000;
const SOURCES = Symbol.for("pi-context.watcher-sources");
/** Shared across extension loads, as pi loads each extension with its own module cache. @type {Map<string, (delta: string) => Promise<string>>} */
const sources = ((/** @type {any} */ holder) => (holder[SOURCES] ??= new Map()))(globalThis);
/**
 * Registers a named context source, which a watcher reads by naming it in its `context`.
 * @param {string} name
 * @param {(delta: string) => Promise<string>} source returns text about the turn's delta
 */
export const registerSource = (name, source) => void sources.set(name, source);
/** The names in the watcher's `context` that no source is registered for. @param {Watcher} watcher */
export const missingSources = (watcher) => watcher.context.filter((name) => !sources.has(name));

/** The `/watcher` lines naming each context source the watcher names that is not registered. @param {Watcher} watcher */
export const sourceNotes = (watcher) => missingSources(watcher).map((name) => `- no context source registered for ${name}`);

/** One source's text for the delta, cut to MAX_SOURCE_CHARS, or empty when it fails or takes over SOURCE_TIMEOUT_MS. */
async function runSource(/** @type {(delta: string) => Promise<string>} */ source, /** @type {string} */ delta) {
	/** @type {any} */
	let timer;
	try {
		const late = new Promise((_, reject) => (timer = setTimeout(reject, SOURCE_TIMEOUT_MS)));
		return String(await Promise.race([source(delta), late]) ?? "").slice(0, MAX_SOURCE_CHARS);
	} catch {
		return "";
	} finally {
		clearTimeout(timer);
	}
}

/**
 * The "Known work" block to append to the prompt: the text of each registered source the watchers name, or empty with none. An unregistered name is skipped.
 * @param {Watcher[]} watchers
 * @param {string} delta
 */
export async function knownWork(watchers, delta) {
	const names = [...new Set(watchers.flatMap(({ context }) => context))].filter((name) => sources.has(name));
	const texts = (await Promise.all(names.map((name) => runSource(/** @type {any} */ (sources.get(name)), delta)))).filter(Boolean);
	return texts.length ? `\n\nKnown work:\n${texts.join("\n")}` : "";
}
