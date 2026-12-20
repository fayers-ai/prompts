// Works out the task ETA of each fork from the table that `fai-prompts eta build` writes, words it as `eta ~12-20m ~1.2M` for the fork list and the status line, and keeps each running fork's progress in a file for the actuals row that the SubagentStop hook adds. Config: `eta.branch_types` and `eta.record_task_text` (read with `fai-prompts settings get`). Env: XDG_STATE_HOME (default ~/.local/state)
const IDS = [
  ['key', (key) => [key.type, key.role, key.agent, key.model]],
  ['model', (key) => [key.type, key.role, key.model]],
  ['type', (key) => [key.type, key.role]],
  ['role', (key) => [key.role]],
]

/** The table as of the last fork start or turn. */
let table

async function stateDir($) {
  return `${(await $.env.get('XDG_STATE_HOME')) || `${await $.env.get('HOME')}/.local/state`}/llm-prompts/eta`
}

/** Reads the table again, leaving none when the file is missing or unreadable. */
export async function loadTable($) {
  try {
    table = JSON.parse(await $.fs.read(`${await stateDir($)}/table.json`))
  } catch {
    table = undefined
  }
}

const spread = (a, b, f) => ({ p50: a.p50 + (b.p50 - a.p50) * f, p80: a.p80 + (b.p80 - a.p80) * f })

/** The row for the key, else for type+role+model, type+role, then role, at `turns`: interpolated between the checkpoint at or below and the next one, else that checkpoint. */
function lookupEta(key, turns) {
  for (const [level, parts] of IDS) {
    const row = table?.rows[JSON.stringify([level, ...parts(key)])]
    const checkpoint = row && Object.keys(row.at).map(Number).filter((at) => at <= turns).sort((a, b) => b - a)[0]
    if (checkpoint === undefined) continue
    const next = Object.keys(row.at).map(Number).filter((at) => at > turns).sort((a, b) => a - b)[0]
    const a = row.at[String(checkpoint)]
    if (next === undefined) return a
    const b = row.at[String(next)]
    const f = (turns - checkpoint) / (next - checkpoint)
    return { minutes: spread(a.minutes, b.minutes, f), turns: spread(a.turns, b.turns, f), tokens: spread(a.tokens, b.tokens, f) }
  }
  return undefined
}

const tokens = (count) => (count >= 1e6 ? `${+(count / 1e6).toFixed(1)}M` : count >= 1000 ? `${Math.round(count / 1000)}k` : String(count))

/** `eta ~12-20m ~1.2M` (one number when both round the same) for what is left after the agent's turns, `eta over p80` once it ran past the p80 minutes of its start estimate, else "". */
export function etaText({ eta, turns, startedAt }, now) {
  if (!eta) return ''
  if (eta.p80Minutes !== undefined && now - startedAt > eta.p80Minutes * 60_000) return 'eta over p80'
  const left = lookupEta(eta.key, turns)
  if (!left) return ''
  const [low, high] = [Math.round(left.minutes.p50), Math.round(left.minutes.p80)]
  return `eta ~${low === high ? low : `${low}-${high}`}m ~${tokens(left.tokens.p50)}`
}

/** The type that the first segment of `branch` gives through a `prefix=type` pair, where the segment is the prefix or starts with it and a dash. */
function branchType(branch, branchTypes) {
  const pairs = branchTypes.map((pair) => String(pair).split('='))
  for (const segment of (branch ?? '').split('/')) {
    const found = pairs.find(([prefix]) => prefix && (segment === prefix || segment.startsWith(`${prefix}-`)))
    if (found?.[1]) return found[1]
  }
  return undefined
}

async function branchTypes($) {
  try {
    return JSON.parse((await $.process.run(['fai-prompts', 'settings', 'get', 'eta.branch_types'], {})).stdout)
  } catch {
    return []
  }
}

async function recordsTaskText($) {
  try {
    return JSON.parse((await $.process.run(['fai-prompts', 'settings', 'get', 'eta.record_task_text'], {})).stdout) === true
  } catch {
    return false
  }
}

/** The key of a fork and the minutes the table gives for it at turn 0, as the median and the 80th percentile. */
export async function startEta($, { role, model, branch }) {
  await loadTable($)
  const type = branchType(branch, await branchTypes($))
  const key = { type: type ?? role, typeSource: type ? 'branch' : 'role', role, agent: null, model: model ?? null }
  const left = lookupEta(key, 0)
  return { key, ...(left && { minutes: left.minutes.p50, p80Minutes: left.minutes.p80 }) }
}

/** Counts a finished turn of the fork and saves its progress where the SubagentStop hook reads it. */
export async function saveProgress($, agentId, agent, e) {
  agent.turns += 1
  for (const [name, field] of [['input', 'input_tokens'], ['output', 'output_tokens'], ['cacheRead', 'cache_read_input_tokens'], ['cacheWrite', 'cache_creation_input_tokens']]) agent.tokens[name] += e.usage?.[field] ?? 0
  const dir = `${await stateDir($)}/running`
  await $.process.run(['mkdir', '-p', dir], {}).catch(() => undefined)
  // The 2000 cap matches the pi extension eta/actuals.ts.
  const progress = { key: agent.eta.key, startedAt: agent.startedAt, taskChars: agent.taskChars, ...((await recordsTaskText($)) && { task: agent.task?.slice(0, 2000) }), turns: agent.turns, outcome: e.isAborted ? 'failed' : 'done', estimate: agent.eta.minutes ?? null, tokens: agent.tokens }
  await $.fs.write(`${dir}/${agentId}.json`, JSON.stringify(progress)).catch(() => undefined)
  await loadTable($)
}
