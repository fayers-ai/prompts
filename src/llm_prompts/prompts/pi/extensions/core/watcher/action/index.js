// The prompt, call text and check of an action watcher, which checks one tool call before it runs. Keep it free of pi imports.
/** @import { Watcher } from "../registry.js" */
import { replyObject, watcherFindings } from "../findings.js";

/** The most characters of a call the watcher checks. A longer call fails the check. */
export const MAX_INPUT_CHARS = 20_000;

/** The system prompt of an action watcher. @param {Watcher} watcher */
export const actionPrompt = ({ keys, meaning }) =>
	[
		"You check one tool call a coding agent is about to run, before it runs. Flag the call only where it matches a flag below.",
		`Reply with only JSON: {${keys}}, where each F is null or {"quote": "<the part of the call that matches>", "confidence": <0 to 1>}.`,
		meaning,
	].join("\n");

/** The text an action watcher reads for a call: its tool name and input. @param {string} toolName @param {unknown} input */
export const actionCall = (toolName, input) => `Tool: ${toolName}\nInput: ${JSON.stringify(input)}`;

/** @param {any} finding */
const isFinding = (finding) => finding === null || (typeof finding === "object" && !Array.isArray(finding) && typeof finding.quote === "string" && typeof finding.confidence === "number");

/** True when a reply holds a JSON object with each of the watcher's flags as null or a finding. @param {string} reply @param {Watcher} watcher */
const shapedReply = (reply, { kinds }) => {
	const parsed = replyObject(reply);
	return Boolean(parsed && kinds.every(([kind]) => Object.hasOwn(parsed, kind) && isFinding(parsed[kind])));
};

/**
 * The problem lines a watcher has with a call: its findings, or why it could not check the call. Empty when the call is fine.
 * `find` looks up the watcher's model, `ask` sends it the system prompt and call, and `usage` records the answer's usage.
 * @template Model
 * @param {Watcher} watcher
 * @param {string} call
 * @param {{ find: (provider: string, id: string) => Model | undefined, ask: (model: Model, systemPrompt: string, call: string) => Promise<{ usage?: unknown, stopReason?: string, errorMessage?: string, content: { type: string, text?: string }[] }>, usage: (model: Model, usage: unknown) => void }} pi
 * @returns {Promise<string[]>}
 */
export async function checkAction(watcher, call, { find, ask, usage }) {
	const [provider, ...id] = watcher.model.split("/");
	const model = provider && id.length ? find(provider, id.join("/")) : undefined;
	const failed = (/** @type {string} */ why) => [`${watcher.label} could not check this call: ${why}`];
	if (call.length > MAX_INPUT_CHARS) return failed(`its input is over ${MAX_INPUT_CHARS} characters`);
	if (!model) return failed(`no model ${JSON.stringify(watcher.model)}`);
	try {
		const answer = await ask(model, actionPrompt(watcher), call);
		if (answer.usage) usage(model, answer.usage);
		if (answer.stopReason === "error" || answer.stopReason === "aborted") return failed(answer.errorMessage ?? answer.stopReason);
		const reply = answer.content.flatMap((block) => (block.type === "text" ? [block.text ?? ""] : [])).join("");
		const found = shapedReply(reply, watcher) && watcherFindings(reply, [watcher]);
		if (!found) return failed("its reply was not the asked JSON");
		const kinds = new Map(watcher.kinds);
		return (found[watcher.name] ?? []).map(({ kind, quote }) => `${watcher.label}: ${kinds.get(kind)}: ${JSON.stringify(quote)}`);
	} catch (error) {
		return failed(String(error));
	}
}
