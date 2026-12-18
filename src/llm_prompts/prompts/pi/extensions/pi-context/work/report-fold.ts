// Cuts the entry of each finished fork in a fork results message, or of those whose work ask is done, to its OUTCOME line and result_fetch ref.
import type { DigestDetails } from "../wake.ts";

const FINISHED = new Set(["done", "found-it"]);

/** `content` with each entry of a fork in `forks` that finished with a ref and, where `done` is set, staffs an ask in it, cut to one line, or undefined when none is. An entry runs from its `[fork NAME CODE]` line to the next one, or to the footer line when `footer` is set. */
export function foldDoneReports(content: string, { forks, footer }: DigestDetails, done?: ReadonlySet<string>): string | undefined {
	const lines = content.split("\n");
	const end = footer ? lines.length - 1 : lines.length;
	const starts = new Map<number, DigestDetails["forks"][number]>();
	let from = -1;
	for (const fork of forks) {
		const at = lines.findIndex((line, index) => index > from && index < end && line.startsWith(`[fork ${fork.name} ${fork.outcome ?? fork.state}]`));
		if (at < 0) continue;
		starts.set(at, fork);
		from = at;
	}
	let folded = false;
	let fork: DigestDetails["forks"][number] | undefined;
	const kept = lines.flatMap((line, index) => {
		const start = starts.get(index);
		fork = index >= end ? undefined : (start ?? fork);
		if (!fork?.ref || (done && (!fork.work || !done.has(fork.work))) || !FINISHED.has(fork.state)) return [line];
		if (!start) return [];
		folded = true;
		return [`[fork ${fork.name}: OUTCOME ${fork.outcome}${fork.replyRef ? ` ref:${fork.replyRef}` : ""}; result_fetch({ref:"${fork.ref}"}) resends it]`];
	});
	return folded ? kept.join("\n") : undefined;
}
