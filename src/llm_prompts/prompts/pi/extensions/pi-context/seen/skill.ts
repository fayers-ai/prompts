// Gives a skill's text to the model in pi's own skill format, or a pointer to it where the session context already holds it.
import fs from "node:fs";
import path from "node:path";
import { stripFrontmatter, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";
import { giveOnce } from "./text.ts";

/** `lead` followed by the skill text, or by a pointer to the entry that holds it. A missing skill gives `lead` alone. */
export function giveSkill(manager: Parameters<typeof giveOnce>[0], agentDir: string, name: string, lead: string): string {
	const file = path.join(agentDir, "skills", name, "SKILL.md");
	if (!fs.existsSync(file)) return lead;
	const body = stripFrontmatter(fs.readFileSync(file, "utf-8")).trim();
	const text = `<skill name="${name}" location="${file}">\nReferences are relative to ${path.dirname(file)}.\n\n${body}\n</skill>`;
	return `${lead}\n\n${giveOnce(manager, { text, match: body, pointer: (id) => `The ${name} skill text is in context above (entry ${id}).` })}`;
}

/** Shows messages of `type`, which carry a `giveSkill` text, as their first line, so the user never sees the skill body. The model still receives the whole content. */
export function registerSkillRenderer(pi: ExtensionAPI, type: string): void {
	pi.registerMessageRenderer(type, (message, _options, theme) => new Text(theme.fg("dim", String(message.content).split("\n", 1)[0]), 0, 0));
}
