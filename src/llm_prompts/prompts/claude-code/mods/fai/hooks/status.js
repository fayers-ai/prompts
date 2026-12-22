// Shows the tokens billed since Claude Code started with their pace, and the pending asks as rows of the status line (not the context use, prompt cache and cost that Claude Code's own status line shows), adds the asks tool to pin and resolve them, and answers /asks and /state with git, the tracked work and the pending asks, and the bare words status and asks typed as a prompt, without a model turn, and /answer to resolve an ask and send its answer.
// Tools: asks
// Commands: /state, /asks, /answer
import { answerEvent, askEvent, askLines, listAsks, openAsks } from '../core/asks.js'
import { askRows, footerUsageRow, formatGit, GIT_STATUS_ARGS, trackRate } from '../core/status.js'
import { NATIVE_STATUS } from '../capabilities.js'
import { forkEtas } from './agents/fork.js'
import { workLines } from './work/work.js'

const BILLED_TOKEN_FIELDS = ['input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens']

const events = []
const rates = []
let billedTokens = 0

function statusRows(usage, now) {
  const asks = openAsks(events)
  const rows = [footerUsageRow(usage, now, billedTokens, trackRate(rates, now, billedTokens), NATIVE_STATUS)]
  const forks = forkEtas(now)
  if (forks.length > 0) rows.push('forks: ' + forks.join(' | '))
  if (asks.length > 0) rows.push('asks: ' + askLines(asks).join(' | '))
  return rows
}

async function readGit($) {
  try {
    const result = await $.process.run(GIT_STATUS_ARGS, { cwd: await $.session.root() })
    return result.exitCode === 0 ? result.stdout : undefined
  } catch {
    return undefined
  }
}

async function stateView($) {
  return [`git: ${formatGit(await readGit($))}`, ...workLines(askRows(openAsks(events)))].join('\n')
}

const SHORTCUT = /^(status|asks)\??$/i

/** Answers the bare word status or asks typed as a prompt, in a session something draws, without a model turn: drops the prompt with the view as the reason Claude Code shows the user, on one line because the reason shows no line breaks. Returns undefined for any other prompt. */
export async function statusShortcut($, e) {
  const word = e.text?.trim().match(SHORTCUT)?.[1].toLowerCase()
  if (!word || (await $.session.surface()) === null) return undefined
  const view = word === 'asks' ? listAsks(events) : await stateView($)
  return { drop: view.split('\n').map((line) => line.trim()).join(' | ') }
}

/** Adds the tokens billed for a completed turn to the total since this process started. */
export function countTurn(e) {
  billedTokens += BILLED_TOKEN_FIELDS.reduce((sum, field) => sum + (e.usage?.[field] ?? 0), 0)
}

/** The pinned asks still open. */
export const pinnedAsks = () => openAsks(events)

export async function registerTools($) {
  await $.tool.register({
    name: 'asks',
    description:
      'Pin an action or decision only the user can take (add, which returns its id), or remove it by that id once answered (resolve). Pinned asks show under the prompt.',
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['add', 'resolve'] },
        text: { type: 'string', description: 'The ask. Only with add' },
        id: { type: 'string', description: 'The ask to resolve. Only with resolve' },
      },
      required: ['action'],
    },
  })
  await $.command.register({ name: 'asks', description: 'List the pending asks' })
  await $.command.register({ name: 'answer', description: 'Answer a pending ask: /answer <id> <text>' })
  await $.command.register({ name: 'state', description: 'Show the git branch, the tracked work and the pending asks' })
}

export function register(on) {
  on('command.run', { command: 'asks' }, async () => ({ text: listAsks(events) }))
  on('command.run', { command: 'answer' }, async ($, e) => {
    try {
      const { event, message } = answerEvent(events, e.args)
      events.push(event)
      $.ui.invalidate('ui.render')
      await $.session.append({ message: { type: 'user', name: 'fai.answer', content: [{ type: 'text', text: message }] } })
      return { text: `answered ${event.id}` }
    } catch (error) {
      return { text: error.message }
    }
  })
  on('command.run', { command: 'state' }, async ($) => ({ text: await stateView($) }))

  on('tool.call', { tool: 'mcp__fai__asks' }, async ($, e) => {
    try {
      const { event, confirmation } = askEvent(events, e)
      if (event) events.push(event)
      $.ui.invalidate('ui.render')
      return { result: confirmation }
    } catch (error) {
      return { result: error.message }
    }
  })

  on('session.measure', async ($, e, next) => {
    $.ui.invalidate('ui.render')
    return next(e)
  })

  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    const rows = statusRows(await $.session.usage(), await $.clock.now())
    const text = [e.props.text, ...rows].filter(Boolean).join('\n')
    return next({ ...e, props: { ...e.props, text } })
  })
}
