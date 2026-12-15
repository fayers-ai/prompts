/** The AFK line that tells main to staff each free writer slot, naming the queued work asks first so main starts them before memory tasks, and the rest by earliest target day. */
export const staffLine = (free: number, queued: readonly string[]): string => {
	const [first, ...rest] = queued;
	const open = "open work no fork owns, earliest target day first: planned or in-progress memory `task/` entities, open issues of your repos that no fork or ask owns, by priority, then oldest first (repos from `work.own_repos` or the workspace), open tickets, your open non-draft PRs that no fork or ask owns and that are not in the merge queue, and other planned work";
	const what = first ? `start queued work ask ${first} with \`work start\` and a fork${rest.length ? `, then ${rest.join(", ")}` : ""}, before other ${open}` : `look for ${open} and start a fork on each`;
	return `MUST staff ${free} free writer slot${free === 1 ? "" : "s"} while AFK: ${what}, or, once, say why none can start.`;
};
