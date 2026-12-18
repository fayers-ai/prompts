/** The stale-ask note: each ask with the reason it is stale, and only the actions that work for it. */
export type StaleAsk = { key: string; reason: string; pr?: boolean };

/** `key (reason)` per ask. An ask with an open PR cannot be done, so it names the wait on its PR instead. */
export const staleText = (stale: StaleAsk[]) =>
	stale.map(({ key, reason, pr }) => `${key} (${reason})${pr ? ` - its PR is open, so \`work wait ${key} on pr\` or a new fork` : ""}`).join(", ");

/** The full note for a stale set: the lead naming the valid actions, then the asks. Empty for an empty set. */
export function staleMessage(stale: StaleAsk[]): string {
	if (!stale.length) return "";
	const lead = stale.every(({ pr }) => pr)
		? "Stale asks, MUST update each: "
		: `Stale asks, MUST update each with \`work wait\`, \`work done\`${stale.some(({ pr }) => pr) ? " (not an ask with an open PR)" : ""}, \`work drop\` or a new fork: `;
	return lead + staleText(stale);
}
