// Compacts an idle session whose context is at least MIN_PERCENT full, LEAD_MS before its prompt cache expires, so the next prompt rebuilds only a small cache.

import { countCompaction } from './telemetry/session-stats.js'

const MIN_PERCENT = 50
const LEAD_MS = 60_000

let timer
/** The agentId of each loop with a turn running, `undefined` for the main loop. */
const running = new Set()

/** True while a turn of the main loop runs. */
export const isTurnRunning = () => running.has(undefined)

/** Re-reads the cache expiry, then waits until LEAD_MS before it or compacts once that time has come. */
async function arm($) {
  timer?.cancel()
  const { context, promptCache } = await $.session.usage()
  const left = (promptCache?.expiresAt ?? 0) - (await $.clock.now())
  if (left > LEAD_MS) timer = $.clock.after(left - LEAD_MS, () => arm($))
  else if (left > 0 && !running.size && (context.percent ?? 0) >= MIN_PERCENT) {
    await $.session.compact().then(countCompaction, () => {})
  }
}

export function register(on) {
  on('turn.start', async ($, e, next) => {
    running.add(e.agentId)
    timer?.cancel()
    return next(e)
  })
}

/** Arms the compaction timer once the last running loop completes its turn. */
export async function completeTurn($, e) {
  running.delete(e.agentId)
  if (!running.size) await arm($)
}
