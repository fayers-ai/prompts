import { linkInterval, streamed, type Link } from "../links.ts";

/** Schedules reads for non-streaming sources at their own intervals. */
export function scheduleLinkReads(links: Link[], lastRead: Map<string, number>, read: () => void): ReturnType<typeof setTimeout> | undefined {
	const now = Date.now();
	const polling = links.filter((link) => !streamed(link));
	if (!polling.length) return;
	const delay = Math.max(1, Math.min(2 ** 31 - 1, ...polling.map((link) => (lastRead.get(link.kind) ?? 0) + linkInterval(link) - now)));
	const timer = setTimeout(read, delay);
	timer.unref();
	return timer;
}
