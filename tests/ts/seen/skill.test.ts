import assert from "node:assert/strict";
import fs from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { giveSkill } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/seen/skill.ts";
import { tempDir } from "../helpers.ts";

function agentWithSkill(name: string, text: string) {
	const agentDir = tempDir("agent");
	const dir = join(agentDir, "skills", name);
	fs.mkdirSync(dir, { recursive: true });
	fs.writeFileSync(join(dir, "SKILL.md"), text);
	return { agentDir, file: join(dir, "SKILL.md"), dir };
}

test("giveSkill appends the skill in pi's skill format to the lead while the session has not seen it", () => {
	const { agentDir, file, dir } = agentWithSkill("afk", "---\nname: afk\n---\n\n# AFK\nDo the work.\n");
	const given = giveSkill(SessionManager.inMemory(), agentDir, "afk", "Read the skill.");
	assert.equal(given, `Read the skill.\n\n<skill name="afk" location="${file}">\nReferences are relative to ${dir}.\n\n# AFK\nDo the work.\n</skill>`);
});

test("giveSkill points to the entry that holds the skill text once it is in context", () => {
	const { agentDir, file } = agentWithSkill("afk", "---\nname: afk\n---\n# AFK\nDo the work.\n");
	const manager = SessionManager.inMemory();
	const id = manager.appendMessage({ role: "toolResult", toolCallId: "1", toolName: "read", content: [{ type: "text", text: fs.readFileSync(file, "utf8") }], isError: false, timestamp: 0 });
	assert.equal(giveSkill(manager, agentDir, "afk", "Read the skill."), `Read the skill.\n\nThe afk skill text is in context above (entry ${id}).`);
});

test("giveSkill returns the lead alone when the skill file is missing", () => {
	assert.equal(giveSkill(SessionManager.inMemory(), tempDir("agent"), "afk", "Read the skill."), "Read the skill.");
});
