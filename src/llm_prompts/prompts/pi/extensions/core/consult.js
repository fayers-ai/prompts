// Shared by the pi extension and the Claude Code mod: the limit, prompts, evidence check and messages of the consult tool. Keep it free of pi and Claude Code imports.

export const MAX_EVIDENCE_BYTES = 16_000;
export const MOD_EXPERT_MODEL = "opus";
export const NO_ANSWER_MESSAGE = "the expert gave no answer";
export const EXPERT_PROMPT =
	"You are an expert advisor. You see only the question and the evidence given, and you have no tools. Answer concisely and concretely. If the evidence is not enough, answer `need more evidence: <what>`.";
/**
 * The consult tool's description. It claims maximum thinking effort only where the host sets an `effort`, which defaults to pi's.
 * @param {{ effort?: string }} [host]
 */
export const consultDescription = ({ effort } = { effort: "max" }) =>
	`Get a second opinion on one question from an expert in a fresh context${effort ? " at maximum thinking effort" : ""}. It has no tools and sees only the question and the evidence you pass, so quote what it needs. It may answer \`need more evidence: X\`.`;
export const CONSULT_DESCRIPTION = consultDescription();
export const QUESTION_DESCRIPTION = "The question for the expert.";
export const EVIDENCE_DESCRIPTION = `Every excerpt the expert needs, at most ${MAX_EVIDENCE_BYTES} bytes in total. It cannot see the session.`;

const PLACEHOLDER = /^(\$\([^()]*\)|\$\{?\w+\}?|<[^<>]+>)$/;

/**
 * Throws when the evidence is over the byte limit, or an item is only an unexpanded placeholder such as `$(cat file)`.
 * @param {string[]} evidence
 */
export function checkEvidence(evidence) {
	evidence.forEach((text, index) => {
		if (PLACEHOLDER.test(text.trim())) throw new Error(`evidence ${index + 1} is only the placeholder ${text.trim()}: paste the real text`);
	});
	const encoder = new TextEncoder();
	const size = evidence.reduce((total, text) => total + encoder.encode(text).length, 0);
	if (size > MAX_EVIDENCE_BYTES) throw new Error(`evidence is ${size} bytes, over the ${MAX_EVIDENCE_BYTES} limit`);
}

/**
 * The message the expert reads.
 * @param {string} question
 * @param {string[]} evidence
 */
export const expertMessage = (question, evidence) => [question, ...evidence.map((text, index) => `Evidence ${index + 1}:\n${text}`)].join("\n\n");
