// Sends each main turn and typed prompt to the configured watchers, cheap models that flag what it shows, runs their tool watchers, and adds their findings to the next prompt, the status line and /watcher.
// Commands: /watcher
import { INVALID_JSON, RECENT_FINDINGS, askGrouped, budgetReached, registerSource, turnWaste, deltaLine, findingLine, freshState, groupKey, knownWork, missingModel, skipsTurn, sourceNotes, userTurns, watcherFindings, watcherMessage, watcherNote, watcherPrompt, watcherRegistry } from '../../core/watcher/index.js'
import { GH_TIMEOUT_MS, githubIssues, issueListArgs, memoryCall, memoryTasks, memoryUrl, recentReplies, shortlist } from '../../core/readers/index.js'
import '../../core/watcher-sources/index.js'
import { toolFollowUp } from '../../core/watch/tool-watcher.js'
import { forkTasks } from '../agents/fork.js'
import { isAfk } from '../afk/mode.js'
import { mcpServers, runClaudeChild, toolServers } from './claude-child.js'

const WATCHERS_FILE = new URL('../../watchers.json', import.meta.url).pathname

let watchers = []

/** The live watchers loaded from the watcher settings. */
export const loadedWatchers = () => watchers
const states = new Map()
const findings = []
const turns = userTurns()
let sessionMessages = []
const notices = []
let seen = 0
let inFlight = false
let asking = Promise.resolve()
let followUp
let session = {}
let settings = {}
/** The tool watchers with an MCP server the Claude Code MCP config does not hold. */
const unserved = new Set()

/** The watcher transcript lines of Claude Code session messages, each tool use as a call and its result. */
const turnLines = (messages) =>
  messages
    .flatMap(({ role, text, toolUses = [] }) => [
      deltaLine({ role, content: [{ type: 'text', text }, ...toolUses.map((use) => ({ type: 'toolCall', name: use.tool.replace(/^mcp__fai__/, ''), arguments: use.input }))] }),
      ...toolUses.map((use) => deltaLine({ role: 'toolResult', toolName: use.tool.replace(/^mcp__fai__/, ''), content: use.text ?? JSON.stringify(use.result) })),
    ])
    .filter(Boolean)

/** Counts a call of the watcher, with its cost, and returns its finding lines. */
const record = turns.counted((watcher, found, cost = 0) => {
  const state = states.get(watcher.name)
  const lines = found.map(findingLine(watcher))
  state.calls++
  state.spent += cost
  state.recent = [...state.recent, ...lines].slice(-RECENT_FINDINGS)
  if (watcher.budget > 0 && watcher.tools.length && state.spent >= watcher.budget && state.spent - cost < watcher.budget) notices.push(budgetReached(watcher))
  return lines
})

/** Whether a watcher's finding lines call for its act line: any line, or one of an `actOn` kind. */
const acts = ({ actOn, kinds }, lines) => !actOn || kinds.some(([key, label]) => actOn.includes(key) && lines.some((line) => line.includes(`- ${label}:`)))

/** A watcher's finding lines without the kinds only its tool watcher gets. */
const withoutFollowUpOnly = ({ followUpOnly = [], kinds }, lines) => {
  const hidden = kinds.filter(([key]) => followUpOnly.includes(key)).map(([, label]) => `- ${label}:`)
  return lines.filter((line) => !hidden.some((prefix) => line.startsWith(prefix)))
}

/** Appends each finding line to the maintenance queue file, as pi's maintenance queue reads it. */
async function queueFindings($, lines) {
  const entries = lines.flatMap((line) => {
    const [, kind, quote] = /^- ([^:]+): (".*")$/.exec(line) ?? []
    return kind ? [`${JSON.stringify({ id: Math.random().toString(16).slice(2, 10), cwd: session.cwd, kind, quote: JSON.parse(quote) })}\n`] : []
  })
  if (entries.length) await $.process.run(['sh', '-c', 'mkdir -p "$(dirname "$0")" && printf %s "$1" >> "$0"', settings.maintenanceQueue, entries.join('')])
}

/** Keeps a lead watcher's findings for the next prompt. A maintenance watcher's go to the session in the maintenance directory, and to the queue file outside it. */
async function keep($, watcher, lines) {
  if (watcher.dry || !lines.length) return
  const all = [...lines, ...(watcher.act && acts(watcher, lines) ? [watcher.act] : [])]
  if (watcher.scope !== 'maintenance') return void findings.push(...all)
  const dir = settings.maintenanceDir?.replace(/\/+$/, '')
  if (dir && session.cwd !== dir && !session.cwd.startsWith(`${dir}/`)) return queueFindings($, lines)
  await $.session.append({ message: { type: 'user', name: 'fai.watcher', content: [{ type: 'text', text: watcherNote(all) }] } })
}

/** Keeps the findings, after its tool watchers ran on them where it has any. */
async function deliver($, watcher, lines, turn) {
  if (watcher.dry || !lines.length || !followUp.follows(session, watcher).length) return keep($, watcher, lines)
  const ran = await followUp(session, watcher, lines, turn, notices)
  for (const each of [{ watcher, lines: withoutFollowUpOnly(watcher, lines) }, ...ran]) await keep($, each.watcher, each.lines)
  $.ui.invalidate('ui.render')
}

/** Asks one model about the turn for these watchers, and delivers their findings. */
async function ask($, model, group, turn) {
  const attempt = async (each) => {
    const answer = await $.model.complete({ model, system: watcherPrompt(each) + (await knownWork(each, turn)), prompt: watcherMessage(turn) }).catch((error) => ({ isAnswered: false, reason: String(error) }))
    const found = answer.isAnswered ? watcherFindings(answer.text ?? '', each, turn) : undefined
    const { input_tokens = 0, output_tokens = 0, cache_read_input_tokens = 0, cache_creation_input_tokens = 0 } = answer.usage ?? {}
    return { found, failure: found ? undefined : (answer.reason ?? INVALID_JSON), tokens: input_tokens + output_tokens + cache_read_input_tokens + cache_creation_input_tokens }
  }
  for (const { watchers: each, call, retried } of await askGrouped(attempt, group)) {
    if (call.failure && !retried) notices.push(`${each.map(({ label }) => label).join(' and ')} call failed: ${call.failure}`)
    for (const watcher of each) {
      const state = states.get(watcher.name)
      state.tokens = (state.tokens ?? 0) + Math.round(call.tokens / each.length)
      deliver($, watcher, record(watcher, call.found?.[watcher.name] ?? []), turn).catch((error) => notices.push(`${watcher.label}: ${error}`))
    }
  }
  $.ui.invalidate('ui.render')
}

/** The live watchers asked on a turn or a user message, by `trigger`. */
const liveOn = (trigger) => watchers.filter((watcher) => watcher.on && watcher.model && watcher.trigger === trigger && !watcher.after && !watcher.actions.length)

/** Asks these watchers about the turn, one call per group. */
function askAll($, run, turn) {
  const groups = [...new Set(run.map(groupKey))].map((key) => run.filter((watcher) => groupKey(watcher) === key))
  return Promise.all(groups.map((group) => ask($, group[0].model, group, turn)))
}

/** Sends a typed prompt of the main session to each live user-message watcher in the background, one prompt at a time. */
export function watchPrompt($, e) {
  if (e.agentId && e.agentId !== 'main') return
  if (e.command || (e.origin && !['composer', 'bridge', 'sdk'].includes(e.origin.kind))) return
  const live = liveOn('user_message')
  const message = deltaLine({ role: 'user', content: e.text })
  if (!live.length || !message) return
  asking = asking.then(() => askAll($, live, message)).catch((error) => notices.push(`Watcher call failed: ${error}`))
}

/** For a main-session turn, sends the messages since the last call, or all of them after a compaction, to each model of the live watchers, once a new user message is among them and no call is running. */
export async function watchTurn($, e) {
  if (e.agentId && e.agentId !== 'main') return
  const live = liveOn('turn')
  if (inFlight || !live.length) return
  const messages = await $.session.messages()
  if (messages.length < seen) seen = 0
  const fresh = messages.slice(seen)
  if (!fresh.some(({ role }) => role === 'user')) return
  seen = messages.length
  sessionMessages = messages
  inFlight = true
  const turn = turnLines(fresh).join('\n')
  const ready = turns.spoke(live)
  const run = live.filter((watcher) => ready(watcher) && !skipsTurn(watcher, turn))
  askAll($, run, turn).finally(() => {
    inFlight = false
  })
}

/** The watcher settings install wrote beside the plugin's core, or none when the file is missing or unreadable. */
export async function readConfig($) {
  try {
    return JSON.parse(await $.fs.read(WATCHERS_FILE))
  } catch {
    return {}
  }
}

/** A tool watcher's spend in USD, or the tokens of the other watchers' calls, whose cost the mods API does not give. */
const spend = ({ name, tools }) => {
  const { spent, tokens } = states.get(name)
  if (tools.length) return `, $${spent.toFixed(4)} spent`
  return tokens ? `, ${tokens} tokens` : ''
}

const summary = (watcher) =>
  [
    `${watcher.label}: ${watcher.on ? (watcher.model || 'no model') + (watcher.dry ? ' (dry run)' : '') : 'off'}, ${states.get(watcher.name).calls} calls${spend(watcher)}`,
    ...states.get(watcher.name).recent,
    ...sourceNotes(watcher),
  ].join('\n')

/** Reads the watcher settings and adds /watcher. */
export async function loadWatchers($) {
  const config = await readConfig($)
  settings = config
  watchers = watcherRegistry((key) => config[key], { afk: isAfk }).filter(({ scope }) => scope === 'lead' || config.maintenance === true)
  for (const watcher of watchers) states.set(watcher.name, freshState())
  notices.push(...watchers.filter((watcher) => watcher.on && !watcher.model).map(missingModel))
  const cwd = await $.session.root()
  session = { cwd }
  const claudeJson = await $.fs.read(`${await $.env.get('HOME')}/.claude.json`).catch(() => undefined)
  const servers = mcpServers(claudeJson)
  unserved.clear()
  for (const watcher of watchers.filter((each) => each.on && each.tools.length)) {
    const missing = toolServers(watcher).filter((name) => !(name in servers))
    if (!missing.length) continue
    unserved.add(watcher.name)
    notices.push(`${watcher.label}: the MCP server ${missing.join(', ')} is not in the Claude Code MCP config, so the watcher is skipped.`)
  }
  const budgets = {
    watching: (_ctx, watcher) => watcher.on && !unserved.has(watcher.name) && !(watcher.budget > 0 && states.get(watcher.name).spent >= watcher.budget),
    watcherModel: (_ctx, { model }) => (model ? { provider: 'claude', id: model } : undefined),
    charge: (watcher, call) => record(watcher, call.found[watcher.name] ?? [], call.cost),
    affordable: (_model, affordable) => affordable,
    stateOf: (name) => states.get(name),
  }
  followUp = toolFollowUp({ appendUsage: () => {}, on: () => {} }, budgets, () => watchers, () => {}, (call) => runClaudeChild($, call))
  registerSource('turn-waste', async (delta) => turnWaste(delta))
  registerSource('forks', async (delta) => shortlist(forkTasks().map(({ name, task }) => ({ id: name, title: task })), delta))
  registerSource('recent-replies', async () => recentReplies(sessionMessages.map(({ role, text }) => ({ type: 'message', message: { role, content: text } }))))
  registerSource('memory-tasks', memoryTasks({ cwd: () => cwd, call: memoryCall(memoryUrl(await $.env.get('MCP_MEMORY_URL'), claudeJson)) }))
  registerSource(
    'github-issues',
    githubIssues({
      repos: () => (config.ownRepos ?? []).flatMap((pattern) => /^(?:https:\/\/)?github\.com\/([\w.-]+\/[\w.-]+)$/.exec(pattern)?.[1] ?? []),
      list: async (repo) => {
        let timer
        const timeout = new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error('gh timed out')), GH_TIMEOUT_MS)
        })
        const { exitCode, stdout } = await Promise.race([$.process.run(['gh', ...issueListArgs(repo)], { cwd }), timeout]).finally(() => clearTimeout(timer))
        if (exitCode) throw new Error(`gh issue list ${repo} failed`)
        return JSON.parse(stdout)
      },
    }),
  )
  await $.command.register({ name: 'watcher', description: 'Show each watcher, its calls and its recent findings' })
}

/** The prompt event with the watchers' findings and notices since the last prompt added to its context. */
export function addWatcherNote(e) {
  const note = [watcherNote(findings.splice(0)), ...notices.splice(0)].filter(Boolean).join('\n')
  return note ? { ...e, context: [...(e.context ?? []), note] } : e
}

export function register(on) {
  on('command.run', { command: 'watcher' }, async () => ({ text: watchers.map(summary).join('\n\n') || 'No watchers are configured.' }))

  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    const rows = watchers.flatMap(({ name, label }) => (states.get(name).recent.length ? [`${label}: ${states.get(name).recent.length} flagged`] : []))
    return next({ ...e, props: { ...e.props, text: [e.props.text, ...rows].filter(Boolean).join('\n') } })
  })
}
