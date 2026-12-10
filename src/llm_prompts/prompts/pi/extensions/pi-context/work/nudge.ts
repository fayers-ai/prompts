/** The AFK line that tells main to staff each free writer slot, naming the queued work asks first so main starts them before memory tasks. */
export const staffLine = (free: number, queued: readonly string[]): string => {
	const [first, ...rest] = queued;
	const memory = "planned or in-progress `task/` entities no fork owns";
	const what = first ? `start queued work ask ${first} with \`work start\` and a fork${rest.length ? `, then ${rest.join(", ")}` : ""}, before other open work such as ${memory.replace(" `", " memory `")}` : `search memory for ${memory} and start a fork on each`;
	return `MUST staff ${free} free writer slot${free === 1 ? "" : "s"} while AFK: ${what}, or say why none can start.`;
};
