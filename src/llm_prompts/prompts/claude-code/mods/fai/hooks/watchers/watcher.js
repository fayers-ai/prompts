// Sends each main turn to the configured watchers, cheap models that flag what the turn shows, and adds their findings to the next prompt, the status line and /watcher.
import { INVALID_JSON, RECENT_FINDINGS, askGrouped, registerSource, turnWaste, deltaLine, findingLine, freshState, groupKey, knownWork, missingModel, skipsTurn, sourceNotes, userTurns, watcherFindings, watcherMessage, watcherNote, watcherPrompt, watcherRegistry } from '../../core/watcher/index.js'
import { GH_TIMEOUT_MS, githubIssues, issueListArgs, memoryCall, memoryTasks, memoryUrl, recentReplies, shortlist } from '../../core/readers/index.js'
import '../../core/watcher-sources/index.js'
import { forkTasks } from '../agents/fork.js'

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

/** The watcher transcript lines of Claude Code session messages, each tool use as a call and its result. */
const turnLines = (messages) =>
  messages
    .flatMap(({ role, text, toolUses = [] }) => [
      deltaLine({ role, content: [{ type: 'text', text }, ...toolUses.map((use) => ({ type: 'toolCall', name: use.tool, arguments: use.input }))] }),
      ...toolUses.map((use) => deltaLine({ role: 'toolResult', toolName: use.tool, content: use.text ?? JSON.stringify(use.result) })),
    ])
    .filter(Boolean)

/** Asks one model about the turn for these watchers, and keeps their findings for the next prompt. */
async function ask($, model, group, turn) {
  const attempt = async (each) => {
    const answer = await $.model.complete({ model, system: watcherPrompt(each) + (await knownWork(each, turn)), prompt: watcherMessage(turn) }).catch((error) => ({ isAnswered: false, reason: String(error) }))
    const found = answer.isAnswered ? watcherFindings(answer.text ?? '', each, turn) : undefined
    return { found, failure: found ? undefined : (answer.reason ?? INVALID_JSON) }
  }
  for (const { watchers: each, call, retried } of await askGrouped(attempt, group)) {
    if (call.failure && !retried) notices.push(`${each.map(({ label }) => label).join(' and ')} call failed: ${call.failure}`)
    for (const watcher of each) {
      const state = states.get(watcher.name)
      const lines = turns.counted((each, found) => found.map(findingLine(each)))(watcher, call.found?.[watcher.name] ?? [])
      state.calls++
      state.recent = [...state.recent, ...lines].slice(-RECENT_FINDINGS)
      if (!watcher.dry) findings.push(...lines)
    }
  }
  $.ui.invalidate('ui.render')
}

/** For a main-session turn, sends the messages since the last call, or all of them after a compaction, to each model of the live watchers, once a new user message is among them and no call is running. */
export async function watchTurn($, e) {
  if (e.agentId && e.agentId !== 'main') return
  const live = watchers.filter((watcher) => watcher.on && watcher.model && !watcher.actions.length)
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
  const keys = [...new Set(run.map(groupKey))]
  Promise.all(keys.map((key) => run.filter((watcher) => groupKey(watcher) === key)).map((group) => ask($, group[0].model, group, turn))).finally(() => {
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

const summary = (watcher) =>
  [
    `${watcher.label}: ${watcher.on ? (watcher.model || 'no model') + (watcher.dry ? ' (dry run)' : '') : 'off'}, ${states.get(watcher.name).calls} calls`,
    ...states.get(watcher.name).recent,
    ...sourceNotes(watcher),
  ].join('\n')

/** Reads the watcher settings and adds /watcher. */
export async function loadWatchers($) {
  const config = await readConfig($)
  watchers = watcherRegistry((key) => config[key]).filter(({ scope, trigger }) => scope === 'lead' && trigger === 'turn')
  for (const watcher of watchers) states.set(watcher.name, freshState())
  notices.push(...watchers.filter((watcher) => watcher.on && !watcher.model).map(missingModel))
  const cwd = await $.session.root()
  registerSource('turn-waste', async (delta) => turnWaste(delta))
  registerSource('forks', async (delta) => shortlist(forkTasks().map(({ name, task }) => ({ id: name, title: task })), delta))
  registerSource('recent-replies', async () => recentReplies(sessionMessages.map(({ role, text }) => ({ type: 'message', message: { role, content: text } }))))
  registerSource('memory-tasks', memoryTasks({ cwd: () => cwd, call: memoryCall(memoryUrl(await $.env.get('MCP_MEMORY_URL'), await $.fs.read(`${await $.env.get('HOME')}/.claude.json`).catch(() => undefined))) }))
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
