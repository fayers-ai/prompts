// Shared by the pi extension and the Claude Code mod: the wording checks a reply must pass and the note that names the failed ones. Keep it free of pi and Claude Code imports.

const REPLY_CHECKS = ["banned-word", "semicolon"];
const SKIPPED = /(`{3,}|~{3,})[\s\S]*?(\1|$)|(`+).+?\3|"[^"\n]*"|\]\([^)\n]*\)|<[a-z][a-z0-9+.-]*:[^<>\s]*>/gi;
const BARE_URL = /https?:\/\/\S+/i;
const AGREEING_OPENER = /^[^\p{L}\p{N}]*(?:you(?:'|\u2019)re (?:absolutely |completely |totally )?(?:right|correct)|you are (?:absolutely |completely |totally )?(?:right|correct)|good catch|great catch|that was my (?:mistake|fault|error))/iu;

/**
 * The reply checks of the prompt-lint.json text, or none where the text does not parse.
 * @param {string} json
 * @returns {Record<string, RegExp>}
 */
export function replyChecks(json) {
	try {
		const listed = JSON.parse(json);
		return Object.fromEntries(REPLY_CHECKS.flatMap((name) => (listed[name] ? [[name, new RegExp(listed[name].pattern, listed[name].flags)]] : [])));
	} catch {
		return {};
	}
}

/**
 * The note for the next turn naming each check the reply fails outside code, quotes and links, or undefined where it passes.
 * @param {string} text
 * @param {Record<string, RegExp>} checks
 */
export function replyNote(text, checks) {
	const prose = text.replace(SKIPPED, "");
	const found = Object.entries(checks).flatMap(([name, pattern]) => (pattern.test(prose) ? [name] : []));
	if (BARE_URL.test(prose)) found.push("bare-url");
	const opener = AGREEING_OPENER.exec(text);
	if (opener) found.push(`agreeing-opener ("${opener[0].trim()}")`);
	return found.length ? `Your last reply broke the wording rules: ${found.join(", ")}. Split sentences instead of using semicolons, avoid banned words, write each URL as a markdown link, and open with the finding, not with agreement.` : undefined;
}
