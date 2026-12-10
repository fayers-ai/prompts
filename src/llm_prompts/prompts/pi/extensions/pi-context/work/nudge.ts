/** The AFK slots-note nudge to staff open work, naming the queued work asks first so main starts them before memory tasks. */
export const staffNudge = (queued: readonly string[]): string => {
	const [first, ...rest] = queued;
	if (!first) return "with a writer slot free, staff open work per the afk skill, such as planned or in-progress memory tasks no fork owns";
	return `with a writer slot free, start queued work ask ${first} with \`work start\` and a fork${rest.length ? `, then ${rest.join(", ")}` : ""}, before staffing other open work per the afk skill, such as planned or in-progress memory tasks no fork owns`;
};
