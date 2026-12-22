// The check for a spawn prompt that is a step recipe. Keep it free of pi imports.

const EDIT_VERBS = "edit|add|change|replace|rename|remove|update|run|write|fix";
const ORDERED_LINE = new RegExp(`^\\s*(?:(?:\\d+[.):]|[-*])\\s+)?step\\s+\\d+\\b|^\\s*(?:\\d+[.):]|[-*])\\s+(?:${EDIT_VERBS})\\b`, "gim");
const STEP_WORD = /\bstep\s+\d+\b/gi;
const FILE_LINE = /[\w./-]+\.[A-Za-z]{1,5}:\d+/g;
const TEST_LIST = /\btests?\s+(?:per|for each)\s+fix\b|\bper-fix\s+tests?\b|(?:^|\n)\s*[-*]?\s*fix\s+\w+:\s*test_\w+/i;

/**
 * Whether a spawn prompt reads as a step recipe, a file:line list or a per-fix test list.
 * A file:line list counts only in a new fork task, as a steer or resume often relays findings.
 * @param {unknown} text
 * @param {{ fresh?: boolean }} [opts]
 * @returns {boolean}
 */
export function isStepRecipe(text, { fresh = true } = {}) {
	if (typeof text !== "string" || !text) return false;
	const count = (/** @type {RegExp} */ re) => (text.match(re) ?? []).length;
	return count(ORDERED_LINE) >= 2 || count(STEP_WORD) >= 2 || (fresh && count(FILE_LINE) >= 2) || TEST_LIST.test(text);
}

export const RECIPE_NOTE = "Note: this spawn prompt looks like a step recipe. State the goal, the constraints, the facts the delegate cannot find, and what to report instead.";
