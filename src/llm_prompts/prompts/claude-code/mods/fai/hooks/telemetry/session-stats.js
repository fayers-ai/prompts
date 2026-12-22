// Keeps the main loop's totals (model calls, cost, context, cache reads, input, output and cache-write tokens, compactions, wall time and its split into model calls, tool calls and user waits, and the wait per tool) in a file named after the session root, which the llm-prompts SessionEnd hook sends as a `pi_session` event.
// Features: session-stats

/** The totals file of the session in `root`, under the home directory `home`. */
export const statsFile = (home, root) => `${home}/.claude/fai-session-stats-${root.replace(/[^A-Za-z0-9]/g, '-')}.json`

let sums
let idleSince

async function totals($) {
  sums ??= { model: '', calls: 0, cost: 0, context: 0, peak: 0, cacheRead: 0, inputTokens: 0, outputTokens: 0, cacheWriteTokens: 0, toolMs: {}, compactions: 0, inferenceMs: 0, commandMs: 0, userMs: 0, startedAt: await $.clock.now() }
  return sums
}

/** Counts one compaction of the session. */
export function countCompaction() {
  if (sums) sums.compactions++
}

/** Adds one main-loop model request of `ms` and its usage to the totals. */
async function countRequest($, model, usage, ms) {
  const s = await totals($)
  const context = usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens
  Object.assign(s, {
    model: typeof model === 'string' && model ? model : s.model,
    calls: s.calls + 1,
    context: s.context + context,
    peak: Math.max(s.peak, context),
    cacheRead: s.cacheRead + usage.cache_read_input_tokens,
    inputTokens: s.inputTokens + usage.input_tokens,
    outputTokens: s.outputTokens + usage.output_tokens,
    cacheWriteTokens: s.cacheWriteTokens + usage.cache_creation_input_tokens,
    inferenceMs: s.inferenceMs + ms,
  })
}

/** Writes the totals of the main loop's finished turn to the session's totals file. */
export async function saveTurn($, e) {
  if (e.agentId || !sums?.calls) return
  const now = await $.clock.now()
  idleSince = now
  const { startedAt, ...stats } = sums
  stats.cost = (await $.session.usage())?.cost?.usd ?? 0
  const file = statsFile(await $.env.get('HOME'), await $.session.root())
  await $.fs.write(file, JSON.stringify({ ...stats, wallMs: now - startedAt })).catch(() => {})
}

/** Adds the user's wait since the last main turn to the totals, once a prompt arrives. */
export async function countPrompt($) {
  if (idleSince === undefined || !sums) return
  sums.userMs += (await $.clock.now()) - idleSince
  idleSince = undefined
}

/** Runs the model request of the `turn.step` event `e` and adds it to the totals of the main loop. */
export async function* timeStep($, e, next) {
  if (!e.agentId) await totals($)
  const start = await $.clock.now()
  const result = yield* next(e)
  if (!e.agentId && result?.usage) await countRequest($, e.model ?? result.model, result.usage, (await $.clock.now()) - start)
  return result
}

/** Runs the tool call `e` and adds its wait to the totals of the main loop. */
export async function timeTool($, e, next) {
  if (e.agentId) return next(e)
  const start = await $.clock.now()
  try {
    return await next(e)
  } finally {
    const s = await totals($)
    const ms = (await $.clock.now()) - start
    s.commandMs += ms
    s.toolMs[e.tool] = (s.toolMs[e.tool] ?? 0) + ms
  }
}
