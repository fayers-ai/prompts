// Finds where a warm fork's compaction cuts for compact_now scope inherited: at the fork's first own entry, so the summary replaces only the entries seeded from main.
// Env: PI_CONTEXT_FORK_MODE (warm in a warm fork), PI_CONTEXT_CHILD (the handshake file, whose inherited field is the last seeded entry ID)
import { readHandshake } from "../roles.ts";

export const NOT_WARM = "scope inherited works only in a warm fork.";

/** True in a warm fork. */
export const isWarmFork = () => Boolean(process.env.PI_CONTEXT_CHILD) && process.env.PI_CONTEXT_FORK_MODE === "warm";

/** The ID of the entry after the last inherited one, or undefined when the handshake or the entry is missing. A null inherited means the first entry is the fork's own. */
export const firstOwnEntryId = (entries: { id: string }[]): string | undefined => {
	const handshake = readHandshake(process.env.PI_CONTEXT_CHILD ?? "");
	if (handshake?.inherited === undefined) return undefined;
	const at = handshake.inherited === null ? -1 : entries.findIndex((entry) => entry.id === handshake.inherited);
	return handshake.inherited !== null && at < 0 ? undefined : entries[at + 1]?.id;
};
