// Checks each call of an action watcher's `before` tools with the watcher's model before the call runs, and denies a flagged call. A dry-run watcher only shows a toast.
import { actionCall, checkAction } from '../../core/watcher/index.js'
import { loadedWatchers } from './watcher.js'

/** The model calls a watcher's check of a call uses, from the Claude Code model API. */
function checkWith($) {
  return {
    find: (name) => name || undefined,
    ask: async (model, system, prompt) => {
      const answer = await $.model.complete({ model, system, prompt })
      return answer.isAnswered ? { stopReason: 'stop', content: [{ type: 'text', text: answer.text ?? '' }] } : { stopReason: 'error', errorMessage: answer.reason, content: [] }
    },
    usage: () => {},
  }
}

/** The denial of a call an action watcher flags, or none. */
export async function actionDenial($, e) {
  const { tool, tool_use_id: _id, agentId: _agent, ...input } = e
  const watchers = loadedWatchers().filter((watcher) => watcher.on && watcher.actions.some((name) => name.toLowerCase() === tool.toLowerCase()))
  if (!watchers.length) return undefined
  const call = actionCall(tool, input)
  const results = await Promise.all(watchers.map(async (watcher) => ({ watcher, lines: await checkAction(watcher, call, checkWith($)) })))
  for (const { watcher, lines } of results) if (watcher.dry && lines.length) $.ui.toast(`would block: ${lines.join('\n')}`)
  const lines = results.flatMap(({ watcher, lines }) => (watcher.dry ? [] : lines))
  return lines.length ? { deny: `${lines.join('\n')}\nBlocked: only the user can allow this call. Do not retry it or work around it.` } : undefined
}
