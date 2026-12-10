// Draws a widget of a header over labelled rows, for the asks and work widgets.
import { getMarkdownTheme, type Theme } from "@earendil-works/pi-coding-agent";
import { Markdown, truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

/** One panel row: a short label, such as an id or status, and its one-line text, or a list of items that wrap only between items. A `markdown` row renders its text as markdown. */
export type PanelRow = { label: string; text: string | string[]; markdown?: boolean };

/** Pi caps a string-array widget at this many lines. */
const MAX_PANEL_LINES = 10;

/** A string row is cut to one line, so markdown renders at a width no row reaches. */
const MARKDOWN_WIDTH = 10_000;

/** Below this many columns for the text, rows drop the shared label column, and a list row puts its label on its own line. */
const MIN_TEXT_WIDTH = 12;

export const DOT = " \u00b7 ";

/** pi.events channel a widget other than the asks emits after it is set, as pi stacks widgets in the order each was last set. */
export const PANEL_SET_EVENT = "panel:set";

/**
 * A widget with a dim header line, the title and its meta joined by a dot, over rows whose labels share one column.
 * A string row stays on one line, cut with an ellipsis. Every line is cut to the render width.
 * `paint` builds the header and rows from the theme, so a theme change repaints them.
 */
export const panel =
	(paint: (theme: Theme) => { title: string; meta: string; rows: PanelRow[] }) =>
	(_tui: unknown, theme: Theme) => ({
		render(width: number): string[] {
			const { title, meta, rows } = paint(theme);
			const column = Math.max(0, ...rows.map((row) => visibleWidth(row.label)));
			const aligned = width - column - 3 >= MIN_TEXT_WIDTH;
			const indent = " ".repeat(aligned ? column + 3 : 3);
			const textWidth = Math.max(1, width - indent.length);
			const lines = [
				theme.fg("dim", title + DOT + meta),
				...rows.flatMap(({ label, text, markdown }) => {
					const head = ` ${label}${aligned ? " ".repeat(column - visibleWidth(label)) : ""}  `;
					if (typeof text === "string") return [head + oneLine(text, markdown)];
					const items = packItems(text, textWidth, theme.fg("dim", DOT));
					return aligned ? items.map((line, index) => (index ? indent : head) + line) : [` ${label}`, ...items.map((line) => indent + line)];
				}),
			];
			const shown = lines.length <= MAX_PANEL_LINES ? lines : [...lines.slice(0, MAX_PANEL_LINES - 1), theme.fg("dim", `... (${lines.length - MAX_PANEL_LINES + 1} more)`)];
			return shown.map((line) => truncateToWidth(line, width));
		},
		invalidate() {},
	});

/** A string row's text on one line, rendered as markdown when asked. */
const oneLine = (text: string, markdown?: boolean): string => {
	const line = text.replace(/\s+/g, " ").trim();
	return markdown ? new Markdown(line, 0, 0, getMarkdownTheme()).render(MARKDOWN_WIDTH).join(" ").trim() : line;
};

/** Lays items out on lines of `width`, joined by `separator`, breaking a line only between items and cutting an item longer than a line. */
function packItems(items: string[], width: number, separator: string): string[] {
	const lines: string[] = [];
	for (const item of items) {
		const last = lines.at(-1);
		if (last !== undefined && visibleWidth(last) + visibleWidth(separator) + visibleWidth(item) <= width) lines[lines.length - 1] = last + separator + item;
		else lines.push(truncateToWidth(item, width));
	}
	return lines;
}
