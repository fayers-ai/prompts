// Checks each main answer against the reply wording rules in the plugin's prompt-lint.json and adds a note naming the failed checks to the next prompt.
import { replyChecks, replyNote } from '../../core/reply-lint.js'
import { takeForkListed } from '../agents/fork.js'

const CHECKS_FILE = new URL('../../prompt-lint.json', import.meta.url).pathname

let pending

/** Lints the answer of a finished main turn. */
export async function lintTurn($, e) {
  if (e.agentId || typeof e.answer !== 'string') return
  pending = replyNote(e.answer, replyChecks(await $.fs.read(CHECKS_FILE).catch(() => '')), takeForkListed())
}

/** The prompt event with the pending wording note added to its context. */
export function addReplyNote(e) {
  if (!pending) return e
  const note = pending
  pending = undefined
  return { ...e, context: [...(e.context ?? []), note] }
}

export function register(on) {
  on('turn.complete', async ($, e, next) => {
    await lintTurn($, e)
    return next(e)
  })
}
