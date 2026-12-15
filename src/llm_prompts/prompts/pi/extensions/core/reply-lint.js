// Shared by the pi extension and the Claude Code mod: the wording checks a reply must pass and the note that names the failed ones. Keep it free of pi and Claude Code imports.

const REPLY_CHECKS = ["banned-word", "semicolon"];
const OPENER_CHECK = "agreeing-opener";
const FORK_CHECK = "fork-claim";
const SKIPPED = /(`{3,}|~{3,})[\s\S]*?(\1|$)|(`+).+?\3|"[^"\n]*"|\]\([^)\n]*\)|<[a-z][a-z0-9+.-]*:[^<>\s]*>/gi;
const BARE_URL = /https?:\/\/\S+/i;

/**
 * The reply checks of the prompt-lint.json text, or none where the text does not parse.
 * @param {string} json
 * @returns {Record<string, RegExp>}
 */
export function replyChecks(json) {
	try {
		const listed = JSON.parse(json);
		return Object.fromEntries([...REPLY_CHECKS, OPENER_CHECK, FORK_CHECK].flatMap((name) => (listed[name] ? [[name, new RegExp(listed[name].pattern, listed[name].flags)]] : [])));
	} catch {
		return {};
	}
}

/**
 * The note for the next turn naming each check the reply fails outside code, quotes and links, or undefined where it passes.
 * The fork-claim check applies only where `forkListed` is false, so a turn that read fork_list may state fork facts.
 * @param {string} text
 * @param {Record<string, RegExp>} checks
 * @param {boolean} [forkListed] Whether the turn called fork_list. Defaults to true, which skips the fork-claim check.
 */
export function replyNote(text, checks, forkListed = true) {
	const prose = text.replace(SKIPPED, "");
	const { [OPENER_CHECK]: openerCheck, [FORK_CHECK]: forkCheck, ...wording } = checks;
	const found = Object.entries(wording).flatMap(([name, pattern]) => (pattern.test(prose) ? [name] : []));
	if (BARE_URL.test(prose)) found.push("bare-url");
	const opener = openerCheck?.exec(text);
	if (opener) found.push(`${OPENER_CHECK} ("${opener[0].trim()}")`);
	const forkClaim = !forkListed && forkCheck?.test(prose);
	if (forkClaim) found.push(FORK_CHECK);
	if (!found.length) return undefined;
	const notes = [`Your last reply broke the wording rules: ${found.join(", ")}. Split sentences instead of using semicolons, avoid banned words, write each URL as a markdown link, and open with the finding, not with agreement.`];
	if (opener) notes.push("A user correction of your own claim is a setup failure. Record it: search for a duplicate, create your own task entity, and file an issue.");
	if (forkClaim) notes.push("You stated a fork's model or warm or cold state without a fork_list call in that turn. Call fork_list, re-answer from it, and name the earlier claim as wrong.");
	return notes.join(" ");
}
