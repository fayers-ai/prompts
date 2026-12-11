// Appends one JSON line per tool call (session, role, agent, tool, skill read) to usage-ledger.jsonl in the Claude config dir.
const SKILL_FILE = '/SKILL.md'
const APPEND = ['sh', '-c', 'printf "%s\\n" "$1" >> "$2"', 'sh']
const session = Math.random().toString(36).slice(2)

async function ledgerFile($) {
  return `${(await $.env.get('CLAUDE_CONFIG_DIR')) || `${await $.env.get('HOME')}/.claude`}/usage-ledger.jsonl`
}

async function record($, e) {
  const isAgent = Boolean(e.agentId) && e.agentId !== 'main'
  return {
    ts: await $.clock.now(),
    session,
    role: isAgent ? 'subagent' : 'main',
    ...(isAgent ? { agentId: e.agentId } : {}),
    tool: e.tool,
    ...(e.tool === 'Read' && typeof e.file_path === 'string' && e.file_path.endsWith(SKILL_FILE) ? { skillPath: e.file_path } : {}),
    ...(e.tool === 'Skill' && typeof e.skill === 'string' ? { skill: e.skill } : {}),
  }
}

export function logToolCall($, e) {
  void (async () => $.process.run([...APPEND, JSON.stringify(await record($, e)), await ledgerFile($)]))().catch(() => {})
}
