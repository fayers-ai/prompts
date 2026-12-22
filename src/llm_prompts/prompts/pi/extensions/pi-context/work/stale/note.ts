/** The stale-ask note: each ask with the reason it is stale, and only the actions that work for it. */
export type StaleAsk = { key: string; reason: string; pr?: boolean; waitable?: boolean; waiting?: boolean; pinned?: boolean; loose?: boolean };

/** Whether `work wait <key> on pr` works for the ask: its links allow it, and it is not already waiting on them. */
const canWait = ({ waitable, waiting }: StaleAsk) => !!waitable && !waiting;

/** `key (reason)` per ask. An ask with an open PR cannot be done, so it names its other actions instead. */
export const staleText = (stale: StaleAsk[]) =>
	stale.map((ask) => `${ask.key} (${ask.reason})${ask.pr ? ` - its PR is open, so ${canWait(ask) ? `\`work wait ${ask.key} on pr\` or ` : ""}a new fork` : ""}`).join(", ");

/** The full note for a stale set: the lead naming the valid actions, then the asks. Empty for an empty set. */
export function staleMessage(stale: StaleAsk[]): string {
	if (!stale.length) return "";
	const others = stale.filter(({ pr }) => !pr);
	const links = others.filter((ask) => !ask.waitable && !ask.loose).map((ask) => `\`work link ${ask.key} <ref>\``);
	const waits = others.flatMap((ask) => [...(canWait(ask) ? [`\`work wait ${ask.key} on pr\``] : []), ...(ask.pinned && !ask.waiting && !ask.loose ? [`\`work wait ${ask.key}\``] : [])]);
	const lead = others.length
		? `Stale asks, MUST update each with ${waits.map((hint) => `${hint}, `).join("")}\`work done\`${stale.some(({ pr }) => pr) ? " (not an ask with an open PR)" : ""}, ${links.map((hint) => `${hint}, `).join("")}\`work drop\` or a new fork: `
		: "Stale asks, MUST update each: ";
	return lead + staleText(stale);
}
