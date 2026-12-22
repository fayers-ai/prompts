// Adds the compact_now tool, which compacts the session with the given summary once the turn ends and then starts a turn to carry on, and notes a long main session once per start or compaction.
// Tools: compact_now (params: instructions)
// Features: compact-note
// Config: compactTurns and compactMinutes in watchers.json (from `compact_turns` and `compact_minutes` under `[session]` in config.toml).
import { isTurnRunning } from '../idle-compact.js'
import { countCompaction } from '../telemetry/session-stats.js'
import { COMPACT_DESCRIPTION, CONTINUE_MESSAGE, failedMessage, INSTRUCTIONS_DESCRIPTION, QUEUED_MESSAGE, sessionNote } from '../../core/session/compact.js'
import { readConfig } from '../watchers/watcher.js'

const MS_PER_MINUTE = 60_000
const PERSON = ['composer', 'bridge', 'sdk']

let pending
let limits
let turns = 0
let startedAt
let isNoted = false
let isFailureWoken = false
/** Prompts seen that start a turn of their own. */
let arrivals = 0
/** `arrivals` when compact_now was called. */
let seen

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

/** Starts a turn with `text` where `isWanted`, else leaves it as a note for the next model request. */
async function resume($, text, isWanted) {
  if (!isWanted) return append($, text)
  void $.prompt.submit({ text })
}

export function register(on) {
  on('tool.call', { tool: 'mcp__fai__compact_now' }, async ($, e) => {
    pending = e.instructions
    seen = arrivals
    return { result: QUEUED_MESSAGE }
  })
}

/** Counts a prompt that starts its own turn (one with no `turnId`), and lets a person's prompt allow the next failed compaction to start a turn. */
export function notePrompt(e) {
  if (e.turnId === undefined) arrivals++
  if (PERSON.includes(e.origin?.kind)) isFailureWoken = false
  return e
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
    const isStillIdle = () => e.reason === 'answer' && arrivals === seen && !isTurnRunning()
    try {
      const { skip } = await $.session.compact({ instructions })
      if (skip) throw new Error(skip)
    } catch (error) {
      const isWanted = !isFailureWoken && isStillIdle()
      isFailureWoken ||= isWanted
      return resume($, failedMessage(error.message), isWanted)
    }
    isFailureWoken = false
    countCompaction()
    turns = 0
    startedAt = now
    isNoted = false
    return resume($, CONTINUE_MESSAGE, isStillIdle())
  }
  turns++
  if (isNoted) return
  const { context } = await $.session.usage()
  const note = sessionNote({ turns, minutes: Math.floor((now - startedAt) / MS_PER_MINUTE), percent: context?.percent }, limits)
  if (!note) return
  isNoted = true
  await append($, note)
}
