import path from "node:path";
import { formatSkillsForPrompt, getAgentDir, loadSkills } from "@earendil-works/pi-coding-agent";
import type { Role } from "../../roles.ts";

export type ColdOptions = { model: string; sessionDir: string; cardFile: string; skillsDir: string; session?: string };

/** The arguments of a cold worker: a fresh session, or `session` to continue, on its own model, the cold card in its system prompt and no MCP servers of its own. It loads only the role's skills when the role lists any, as an agent type does, else the skills main loads. */
export function coldArgs(role: Role, { model, sessionDir, cardFile, skillsDir, session }: ColdOptions): string[] {
	const skills = role.skills.length ? ["--no-skills", ...role.skills.flatMap((skill) => ["--skill", path.join(skillsDir, skill)])] : [];
	return ["--mode", "rpc", ...(session ? ["--session", session] : ["--session-dir", sessionDir]), "--model", model, ...skills, "--append-system-prompt", cardFile, "--no-mcp"];
}

/** The name, description and path of the skills a cold worker of `role` in `dir` loads, as pi puts them into its prompt. */
export const skillPrompt = (role: Role, dir: string): string => {
	const agentDir = getAgentDir();
	return formatSkillsForPrompt(loadSkills({ cwd: dir, agentDir, skillPaths: role.skills.map((skill) => path.join(agentDir, "skills", skill)), includeDefaults: !role.skills.length }).skills);
};
