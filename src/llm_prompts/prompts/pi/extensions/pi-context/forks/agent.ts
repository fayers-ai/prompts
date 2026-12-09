import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

type RoleVariants = Record<string, Record<string, { model: string; efforts: Record<string, string> }>>;

const listed = (names: string[]) => names.join(", ");

/** One line naming the installed `role@alias` pairs of `agent-role-variants.json`, such as `Installed: worker@haiku|sonnet, reasoner@opus`, or an empty string when the file is missing or unreadable. */
export function installedAgents(agentDir = getAgentDir()): string {
	try {
		const variants: RoleVariants = JSON.parse(fs.readFileSync(path.join(agentDir, "agent-role-variants.json"), "utf8"));
		const roles = Object.entries(variants).map(([name, aliases]) => `${name}@${Object.keys(aliases).join("|")}`);
		return roles.length ? ` Installed: ${roles.join(", ")}.` : "";
	} catch {
		return "";
	}
}

/** The agent type, model and role an `agent` value (`role`, `role@alias` or `role@alias:effort`) names, from the installed `agent-role-variants.json` and the role's installed agent file. */
export function resolveAgent(agent: string, agentDir = getAgentDir()): { name: string; model: string; role: "reader" | "writer" } {
	let variants: RoleVariants;
	try {
		variants = JSON.parse(fs.readFileSync(path.join(agentDir, "agent-role-variants.json"), "utf8"));
	} catch {
		throw new Error("agent needs agent-role-variants.json in the pi agent directory, which is missing or unreadable: run llm-prompts update");
	}
	const [spec, effort] = agent.split(":", 2);
	const [name, alias] = spec.split("@", 2);
	const aliases = variants[name];
	if (!aliases) throw new Error(`unknown agent ${name}: use one of ${listed(Object.keys(variants))}`);
	const variant = aliases[alias ?? Object.keys(aliases)[0]];
	if (!variant) throw new Error(`unknown alias ${alias} for ${name}: use one of ${listed(Object.keys(aliases))}`);
	const thinking = variant.efforts[effort ?? Object.keys(variant.efforts)[0]];
	if (!thinking) throw new Error(`unknown effort ${effort} for ${spec}: use one of ${listed(Object.keys(variant.efforts))}`);
	let source: string;
	try {
		source = fs.readFileSync(path.join(agentDir, "agents", `${name}.md`), "utf8");
	} catch {
		throw new Error(`agent ${name} needs agents/${name}.md in the pi agent directory, which is missing or unreadable: run llm-prompts update`);
	}
	const excluded = /^excludeTools:(.*)$/m.exec(source);
	if (!excluded) throw new Error(`agent ${name} needs an excludeTools line in agents/${name}.md: run llm-prompts update`);
	return { name, model: `${variant.model}:${thinking}`, role: excluded[1].includes('"write"') ? "reader" : "writer" };
}
