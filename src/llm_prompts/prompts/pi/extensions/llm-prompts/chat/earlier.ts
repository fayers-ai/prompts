// Adds /earlier, a read-only overlay of the user and assistant messages that a compaction removed from the chat view. It reads the session branch and adds nothing to the model's context.
// Commands: /earlier
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { truncateToWidth, wrapTextWithAnsi } from "@earendil-works/pi-tui";

type Block = { type: string; text?: string };
type Entry = { id?: string; type?: string; firstKeptEntryId?: string; message?: { role?: string; content?: string | Block[] } };

/** The terminal rows the overlay leaves free above and below it, besides its head line. */
const MARGIN_ROWS = 4;

const textOf = (content: string | Block[] | undefined): string =>
	typeof content === "string" ? content : (content ?? []).flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");

/** The user and assistant messages before the kept range of the last compaction, as "role: text" blocks. */
export function earlierMessages(branch: Entry[]): string[] {
	const last = branch.map((entry) => entry.type).lastIndexOf("compaction");
	if (last < 0) return [];
	const keptAt = branch.findIndex((entry) => entry.id === branch[last].firstKeptEntryId);
	const end = keptAt >= 0 && keptAt < last ? keptAt : last;
	return branch.slice(0, end).flatMap((entry) => {
		const role = entry.message?.role;
		const text = entry.type === "message" && (role === "user" || role === "assistant") ? textOf(entry.message?.content).trim() : "";
		return text ? [`${role}: ${text}`] : [];
	});
}

export default function (pi: ExtensionAPI) {
	pi.registerCommand("earlier", {
		description: "Show the messages a compaction removed from the chat view (read-only)",
		handler: async (_args, ctx) => {
			const blocks = earlierMessages(ctx.sessionManager.getBranch() as Entry[]);
			if (blocks.length === 0) {
				ctx.ui.notify("No earlier messages: this session has no compaction that removed any.", "info");
				return;
			}
			await ctx.ui.custom<void>(
				(tui, theme, keybindings, done) => {
					let offset = 0;
					const body = (width: number) => blocks.flatMap((block) => [...wrapTextWithAnsi(block, Math.max(1, width)), ""]);
					const rows = () => Math.max(1, (tui.terminal?.rows ?? 24) - MARGIN_ROWS - 1);
					return {
						render(width: number): string[] {
							const all = body(width);
							const top = Math.min(offset, Math.max(0, all.length - rows()));
							const head = `${theme.bold("Earlier messages")} ${theme.fg("dim", "up/down scrolls \u00b7 esc closes")}`;
							return [head, ...all.slice(top, top + rows())].map((line) => truncateToWidth(line, width));
						},
						handleInput(data: string): void {
							if (keybindings.matches(data, "tui.select.cancel")) {
								done();
								return;
							}
							const moves: [string, number][] = [["up", -1], ["down", 1], ["pageUp", -rows()], ["pageDown", rows()]];
							const move = moves.find(([key]) => keybindings.matches(data, `tui.select.${key}` as never));
							if (move) offset = Math.max(0, offset + move[1]);
							tui.requestRender?.();
						},
						invalidate() {},
					};
				},
				{ overlay: true, overlayOptions: { width: "90%", maxHeight: "90%" } },
			);
		},
	});
}
