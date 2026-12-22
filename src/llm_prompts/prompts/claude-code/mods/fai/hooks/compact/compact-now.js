// Adds the compact_now tool, which compacts the session with the given summary once the turn ends, and notes a long main session once per start or compaction.
// Tools: compact_now (params: instructions)
// Features: compact-note
// Config: compactTurns and compactMinutes in watchers.json (from `compact_turns` and `compact_minutes` under `[session]` in config.toml).
import { countCompaction } from '../telemetry/session-stats.js'
import { COMPACT_DESCRIPTION, COMPACT_FAILED, CONTINUE_MESSAGE, INSTRUCTIONS_DESCRIPTION, QUEUED_MESSAGE, sessionNote } from '../../core/session/compact.js'
import { readConfig } from '../watchers/watcher.js'

const MS_PER_MINUTE = 60_000

let pending
let limits
let turns = 0
let startedAt
let isNoted = false

async function append($, text) {
  await $.session.append({ message: { type: 'user', name: 'fai.compact', content: [{ type: 'text', text }] } })
}

export async function registerTools($) {
  await $.tool.register({
    name: 'compact_now',
    description: COMPACT_DESCRIPTION,
    inputSchema: { type: 'object', properties: { instructions: { type: 'string', description: INSTRUCTIONS_DESCRIPTION } }, required: ['instructions'] },
  })
}

export function register(on) {
  on('tool.call', { tool: 'mcp__fai__compact_now' }, async ($, e) => {
    pending = e.instructions
    return { result: QUEUED_MESSAGE }
  })
}

/** Compacts a main turn that queued compact_now, else adds the long-session note once it is due. */
export async function compactTurn($, e) {
  if (e.agentId !== undefined) return
  const now = await $.clock.now()
  limits ??= await readConfig($)
  startedAt ??= now
  if (pending !== undefined) {
    const instructions = pending
    pending = undefined
    try {
      await $.session.compact({ instructions })
    } catch (error) {
      return append($, COMPACT_FAILED + error.message)
    }
    countCompaction()
    turns = 0
    startedAt = now
    isNoted = false
    return append($, CONTINUE_MESSAGE)
  }
  turns++
  if (isNoted) return
  const { context } = await $.session.usage()
  const note = sessionNote({ turns, minutes: Math.floor((now - startedAt) / MS_PER_MINUTE), percent: context?.percent }, limits)
  if (!note) return
  isNoted = true
  await append($, note)
}
