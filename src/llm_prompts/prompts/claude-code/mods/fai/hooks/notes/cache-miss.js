// Adds a note to the next prompt when a model request re-wrote a large part of the prompt cache, naming an idle gap over the cache life as its cause.

import { readConfig } from '../watchers/watcher.js'

const TTL_MS = { '5m': 5 * 60_000, '1h': 60 * 60_000 }

const last = new Map()
let pending

const total = (usage) => usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens

/** Records one finished request of an agent, and the note for a large cache miss against its previous request. */
async function checkRequest($, agentId, usage) {
  const now = await $.clock.now()
  const prev = last.get(agentId)
  last.set(agentId, { usage, now })
  if (!prev) return
  const missTokens = (await readConfig($)).cacheMissTokens
  if (typeof missTokens !== 'number') return
  const missed = Math.min(total(prev.usage), total(usage)) - usage.cache_read_input_tokens
  if (usage.cache_creation_input_tokens < missTokens || missed < missTokens) return
  const gap = now - prev.now
  const ttl = TTL_MS[(await $.session.usage())?.promptCache?.ttl] ?? TTL_MS['5m']
  const cause = gap > ttl ? `a ${Math.round(gap / 60_000)} min idle gap` : 'cause unknown'
  pending = `[cache] miss: ${Math.round(missed / 1000)}k re-written after ${cause}. If an extension or your own action caused it, fix that.`
}

/** The prompt event with the pending cache-miss note added to its context. */
export function addCacheNote(e) {
  if (!pending) return e
  const note = pending
  pending = undefined
  return { ...e, context: [...(e.context ?? []), note] }
}

/** Checks the finished model request `result` of the `turn.step` event `e` for a cache miss. */
export async function checkStep($, e, result) {
  if (result?.usage) await checkRequest($, e.agentId, result.usage)
}
