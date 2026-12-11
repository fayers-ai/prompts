// The one unmatched tool.call hook: runs each feature's check of a tool call, in order. The first check that answers decides the call.
import { forkDenial } from '../agents/fork.js'
import { actionDenial } from '../watchers/action-watch.js'
import { logToolCall } from '../usage/ledger.js'
import { timeTool } from '../telemetry/session-stats.js'

export function register(on) {
  on('tool.call', async ($, e, next) => {
    logToolCall($, e)
    let answer
    answer ??= forkDenial(e)
    answer ??= await actionDenial($, e)
    return answer ?? timeTool($, e, next)
  })
}
