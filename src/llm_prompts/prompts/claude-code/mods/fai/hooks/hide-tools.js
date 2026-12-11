// Hides the tools that wait on a user, AskUserQuestion and the asks tool, from a session that nothing draws, such as `claude -p`, and AskUserQuestion from an AFK session.
import { isAfk } from './afk/mode.js'

const HEADLESS_HIDDEN = ['AskUserQuestion', 'mcp__fai__asks']

export function register(on) {
  on('tool.offer', async ($, e, next) =>
    (isAfk() && e.tool === 'AskUserQuestion') || (HEADLESS_HIDDEN.includes(e.tool) && (await $.session.surface()) === null)
      ? { isOffered: false }
      : next(e))
}
