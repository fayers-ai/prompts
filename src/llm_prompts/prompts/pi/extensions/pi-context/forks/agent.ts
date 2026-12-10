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
	if (!variant) {
		const others = Object.entries(variants).filter(([other, theirs]) => other !== name && alias in theirs).map(([other]) => other);
		const also = others.length ? `. Also with alias ${alias}: ${listed(others)}. Add role writer to run ${others[0]}@${alias} as a writer` : "";
		throw new Error(`unknown alias ${alias} for ${name}: use one of ${listed(Object.keys(aliases))}${also}`);
	}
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

/** The skill directories, relative to the agent dir's `skills` directory, of the skills that `agents/<name>.md` lists by name: each from `skills/<skill>`, else from an installed pi package. A skill found nowhere, or a missing or unreadable file, gives none. */
export function agentSkills(name: string | undefined, agentDir = getAgentDir()): string[] {
	if (!name) return [];
	let listed: string[];
	try {
		listed = JSON.parse(/^skills:(.*)$/m.exec(fs.readFileSync(path.join(agentDir, "agents", `${name}.md`), "utf8"))?.[1] ?? "[]");
	} catch {
		return [];
	}
	const skills = path.join(agentDir, "skills"), modules = path.join(agentDir, "npm", "node_modules");
	const names = (dir: string): string[] => (fs.existsSync(dir) ? fs.readdirSync(dir) : []);
	const installed = names(modules).flatMap((pkg) => (pkg.startsWith("@") ? names(path.join(modules, pkg)).map((sub) => path.join(pkg, sub)) : [pkg])).sort();
	return listed.flatMap((skill) => {
		const found = [path.join(skills, skill), ...installed.map((pkg) => path.join(modules, pkg, "skills", skill))].find((dir) => fs.existsSync(path.join(dir, "SKILL.md")));
		return found ? [path.relative(skills, found)] : [];
	});
}

/** The role with the skills of agent type `name` added after its own. */
export const withAgentSkills = <R extends { skills: string[] }>(role: R, name: string | undefined): R => {
	const skills = agentSkills(name);
	return skills.length ? { ...role, skills: [...new Set([...role.skills, ...skills])] } : role;
};
