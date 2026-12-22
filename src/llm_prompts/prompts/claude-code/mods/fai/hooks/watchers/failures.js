// In maintenance mode, flags each failed tool call of the main agent and adds the failure note to the next prompt. Also links the PR a successful contribute open call opened to the one doing ask.
import { failureWatch } from '../../core/failures/index.js'
import { readConfig } from './watcher.js'
import { linkOpened } from '../work/work.js'

/** Claude Code's Bash tool ends a failed command's error with `Exit code N`. */
const EXIT_LINE = /^Exit code (\d+)[ \t]*$/gm

let failures

/** The pi name of a tool: `bash` for Bash, and a fai tool without its server prefix. */
const toolName = (tool) => (tool === 'Bash' ? 'bash' : String(tool).replace(/^mcp__fai__/, ''))

/** Whether the event is a subagent's. */
const isSubagent = (e) => Boolean(e.agent_id) || Boolean(e.agentId && e.agentId !== 'main')

/** Starts watching for failures when the installed settings turn maintenance mode on. */
export async function loadFailures($) {
  failures = (await readConfig($)).maintenance ? failureWatch({ exitLine: EXIT_LINE }) : undefined
}

/** The prompt event with the failure note added to its context. */
export function addFailureNote(e) {
  const note = failures?.note()
  return note ? { ...e, context: [...(e.context ?? []), note] } : e
}

/** Records a tool result of the main agent. */
const watch = (e, isError, text) => {
  if (failures && !isSubagent(e)) failures.result({ toolName: toolName(e.tool_name), input: e.tool_input, isError, text })
}

export function register(on) {
  on('classic.PostToolUse', async ($, e, next) => {
    watch(e, false, '')
    if (!isSubagent(e)) await linkOpened($, e).catch(() => {})
    return next(e)
  })
  on('classic.PostToolUseFailure', async ($, e, next) => {
    watch(e, true, String(e.error ?? ''))
    return next(e)
  })
}
