// In maintenance mode, flags each failed tool call of the lead (a bash call by its command and exit code, skipping a trailing grep or test that found nothing) and tells it to start an investigation fork for each new class of failure and track it to a fix.
// Also reminds the lead to run the retrospective skill after a compaction or `work done`, until it reads that skill.
// Config: maintenance in pi-context/forks.json (see pi-context/installed.ts)
// Config: settings.json shellCommandPrefix (with pipefail, a trailing grep or test that found nothing still counts)
// Env: PI_CONTEXT_CHILD (set in a delegate, which is not watched)
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { maintenanceOn } from "./pi-context/installed.ts";

const CLASS_CHARS = 120;
const VARIABLE_PART = /"[^"]*"|'[^']*'|`[^`]*`|\b(?:tier|tool|name) [^\s:]+|\d+/g;

const NO_MATCH_LAST_STAGE = /(?:^|\|)\s*(?:grep|rg|test|\[)\s[^|]*$/;
const QUOTED_OR_REDIRECT = /"(?:[^"\\]|\\.)*"|'[^']*'|\d*[<>]&\d+|\d*>&?-/g;

type Block = { type: string; text?: string };

const textOf = (content: Block[]) => content.flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");
const exitCode = (text: string) => /Command exited with code (\d+)\s*$/.exec(text)?.[1];

/** The command with quoted text and fd redirections masked, so their `;`, `&` or `|` do not split it. */
const masked = (command: string) => command.trim().replace(QUOTED_OR_REDIRECT, "_");

/** The command's first word after any leading `cd <dir> &&`, and its exit code. */
const bashClass = (command: string, text: string) =>
	`bash[${masked(command).replace(/^cd\s+\S+\s*&&\s*/, "").split(/\s/)[0]}] exit ${exitCode(text) ?? "?"}`;

/**
 * A single pipeline whose last stage is grep, rg, test or `[`, that exits 1 and prints at most a count, found nothing, which is an answer, not a fault.
 * A command list, pipefail (in the command or the shell prefix) or other output could mean an earlier failure, so it still counts.
 * shortcut: escaped `|` or spaces and quoted command names are not parsed, so such a call may count or be skipped wrongly. Parse the command with a shell lexer if that shows up.
 */
const isNoMatch = (command: string, text: string, prefix: string) =>
	/^\s*(?:\d+\s*)?Command exited with code 1\s*$/.test(text) &&
	!/\|\||[;&\n]|pipefail/.test(`${masked(command)} ${prefix}`) &&
	NO_MATCH_LAST_STAGE.test(masked(command));

/** The tool and its error line (a codemode script's `Script error:` line, else the first line past its header) with quoted names, a name after `tier`, `tool` or `name`, and numbers cut out, so one fault gives one class. */
export function failureClass(toolName: string, content: Block[]): string {
	const text = textOf(content);
	const line =
		/^Script error:\s*(.+)$/m.exec(text)?.[1] ??
		/^Script failed:\s*(.+)$/m.exec(text)?.[1] ??
		text.split("\n").find((each) => each.trim() && !/^(Script (failed|error|completed)|Wall time|Output:)/.test(each.trim())) ??
		text.split("\n")[0] ??
		"";
	return `${toolName}: ${line.trim().replace(VARIABLE_PART, (part) => (/^[a-z]+ /.test(part) ? `${part.split(" ")[0]} _` : "_")).slice(0, CLASS_CHARS)}`;
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_CONTEXT_CHILD) return;
	const known = new Set<string>();
	let pending = new Map<string, { count: number; isNew: boolean }>();
	let retrospectiveDue = false;

	pi.on("session_compact", () => {
		retrospectiveDue = true;
	});

	pi.on("tool_result", (event) => {
		if (event.toolName === "work" && event.input?.action === "done" && !event.isError) retrospectiveDue = true;
		if (event.toolName === "read" && /retrospective\/SKILL\.md$/.test(String(event.input?.path ?? ""))) retrospectiveDue = false;
	});

	pi.on("tool_result", (event) => {
		if (!event.isError || !maintenanceOn()) return;
		const command = event.toolName === "bash" ? String(event.input?.command ?? "") : "";
		const text = textOf(event.content as Block[]);
		if (isNoMatch(command, text, pi.getSettings().shellCommandPrefix ?? "")) return;
		const failure = command ? bashClass(command, text) : failureClass(event.toolName, event.content as Block[]);
		const seen = pending.get(failure);
		pending.set(failure, { count: (seen?.count ?? 0) + 1, isNew: seen?.isNew ?? !known.has(failure) });
		known.add(failure);
	});

	pi.on("before_agent_start", () => {
		const due = retrospectiveDue && maintenanceOn() ? ["Maintenance mode: retrospective due: run the retrospective skill."] : [];
		if (!pending.size) return due.length ? { message: { customType: "failure-watch", content: due.join("\n"), display: false } } : undefined;
		const lines = [...pending].map(([failure, { count, isNew }]) => `- ${isNew ? "NEW " : ""}${failure} (x${count})`);
		const hasNew = [...pending.values()].some(({ isNew }) => isNew);
		pending = new Map();
		const content = [
			"Maintenance mode: failed tool calls since the last turn:",
			...lines,
			...(hasNew ? ["MUST start an investigation fork for each NEW class, `work add` it, and track it to a fix. Do not only record it."] : []),
			...due,
		].join("\n");
		return { message: { customType: "failure-watch", content, display: false } };
	});
}
