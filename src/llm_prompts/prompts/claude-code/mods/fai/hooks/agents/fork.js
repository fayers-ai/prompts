// Adds the fork, fork_resume and fork_list tools. fork runs a task in a background agent. A reader may not edit files, and a writer works in its own git worktree, and its commits land on the main checkout when its turn ends. A team works in its own worktree, forks readers and writers whose commits land there, and reports once its members finish.
// Tools: fork (params: branch, base), fork_resume, fork_list
import { withFetchLock } from '../../core/git/fetch-lock.js'
import { makeLanding, PUSH_REMOTE } from '../../core/landing.js'
import { etaText, saveProgress, startEta } from './eta.js'

const FORK_DESCRIPTION =
  'Run a task in a background agent. A reader works in this repository and may not edit files. A writer works in its own git worktree, and when its turn ends its commits land on this checkout by fast-forward, one landing at a time. A team is a writer that forks readers and writers as its members, and it reports once they finish. Only the main session and a team may fork. The answer arrives as a message from the agent. A note follows with a writer\'s landing result, a failure or an abort, and a team\'s stopped members.'

const FORK_RESUME_DESCRIPTION =
  "Send a new task to a running fork. A writer whose work landed gets its worktree back on its branch from this checkout's HEAD, and its next commits land too."

const FORK_LIST_DESCRIPTION = "List the caller's forks, one line each with role, state, and a writer's or team's worktree and branch."

const TEAM_CARD =
  'You are the team coordinator that was asked for, so do not fork a team. Fork each member with the fork tool as a reader or writer, and give each branch its own writer. A member cannot fork. You work in your own git worktree, and your writers\' commits land there. After you fork them, end your turn without polling or sleeping: each result arrives as a message when its member finishes. Then put any ask of theirs in the asks of your own reply, and report once.'

/** The worktree of each writer or team agent whose work has not landed yet, by agentId. */
const forks = new Map()
/** Each fork's agentId, role, task, owning team's agentId, and worktree when it is not a reader, by `<team agentId>/<name>`, or bare name for the main session's forks. */
const agents = new Map()
const key = (owner, name) => (owner ? `${owner}/${name}` : name)
/** The name and task of each fork the main session started, for the watchers' fork source. */
export const forkTasks = () => [...agents.values()].filter(({ done, owner }) => !done && !owner).map(({ name, task }) => ({ name, task }))
const forkOf = (agentId) => agentId && [...agents.values()].find((agent) => agent.agentId === agentId)
const FORK_TOOLS = ['mcp__fai__fork', 'mcp__fai__fork_resume']
/** The calling team's agentId, or undefined for the main session. */
const teamOf = (agentId) => (forkOf(agentId)?.role === 'team' ? agentId : undefined)
/** The tools a reader may not call, besides MCP tools with "write" in their name. */
const READER_DENIED = ['Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'Agent', 'Task', 'AskUserQuestion', 'mcp__fai__fork', 'mcp__fai__fork_resume']
const UPGRADE_HINT = 'If the task needs this call, reply blocked so your lead can make it or start a writer fork.'
/** The last landing of each repository, so landings run one at a time. */
const queues = new Map()
let listed = false

/** Whether the main session called fork_list since this was last asked, and clears it. */
export function takeForkListed() {
  const was = listed
  listed = false
  return was
}

export async function registerTools($) {
  await $.tool.register({
    name: 'fork',
    description: FORK_DESCRIPTION,
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: 'Short name for the agent and its branch.', pattern: '^[a-z0-9-]{1,24}$' },
        task: { type: 'string', description: 'The self-contained task.' },
        role: { type: 'string', enum: ['reader', 'writer', 'team'], description: 'reader (default), writer, or team.' },
        branch: { type: 'string', description: 'Writer or team only: a branch for its worktree to start on, which it pushes instead of landing on the current branch. A branch already on origin, such as an open PR\'s, starts from its origin tip, without base.' },
        base: { type: 'string', description: 'Writer or team only, with a new branch: the ref it starts from. Default: the current branch.' },
      },
      required: ['name', 'task'],
    },
  })
  await $.tool.register({
    name: 'fork_resume',
    description: FORK_RESUME_DESCRIPTION,
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: 'Name of the running fork.' },
        task: { type: 'string', description: 'The new task.' },
      },
      required: ['name', 'task'],
    },
  })
  await $.tool.register({ name: 'fork_list', description: FORK_LIST_DESCRIPTION, inputSchema: { type: 'object', properties: {} } })
}

/** One line for a fork: name, role and state, then a writer's worktree and branch. */
const forkLine = (agent, now) => {
  const { name, role, tree, done } = agent
  const eta = done ? '' : etaText(agent, now)
  return `${name} [${role}] ${done ? 'done' : 'running'}${tree ? ` \u00b7 ${tree.path} (${tree.branch})` : ''}${eta && ` \u00b7 ${eta}`}`
}

/** The ETA of each running fork that has one, for the status line. */
export const forkEtas = (now) =>
  [...agents.values()].filter(({ done }) => !done).flatMap((agent) => (etaText(agent, now) ? [`${agent.name} ${etaText(agent, now)}`] : []))

/** The landing steps, with git run through the mod's process API. */
async function landingFor($) {
  const exec = async (cwd, argv) => {
    const ran = await $.process.run(argv, { cwd })
    return { code: ran.exitCode, out: ran.stdout + ran.stderr }
  }
  return makeLanding({
    git: withFetchLock((cwd, args) => exec(cwd, ['git', ...args]), exec),
    exists: (file) => $.fs.exists(file),
    homedir: await $.env.get('HOME'),
    removeProvided: async (dir) => ({ code: 1, out: `no worktree provider to remove ${dir}` }),
  }, { forkParams: ['branch', 'base'] })
}

/** `<repo>-worktrees/<name>`, or `<name>-<n>` when that directory or its `fork/` branch exists. */
async function freeDir($, repo, name) {
  for (let n = 1; ; n++) {
    const leaf = n === 1 ? name : `${name}-${n}`
    const dir = `${repo}-worktrees/${leaf}`
    const branch = await $.process.run(['git', 'rev-parse', '--verify', '-q', `refs/heads/fork/${leaf}`], { cwd: repo })
    if (branch.exitCode !== 0 && !(await $.fs.exists(dir))) return dir
  }
}

/** Makes a worktree on a new `fork/<name>` branch from the HEAD of the checkout at root: the main checkout, or a team's worktree. */
async function addWorktree($, root, name) {
  const steps = await landingFor($)
  const repo = await steps.gitOut(root, 'rev-parse', '--show-toplevel')
  const dir = await freeDir($, repo, name)
  const branch = `fork/${dir.slice(dir.lastIndexOf('/') + 1)}`
  const tree = { repo, path: dir, branch, base: await steps.gitOut(repo, 'symbolic-ref', '--short', 'HEAD'), snapshot: await steps.mainSnapshot(repo) }
  await steps.gitOut(repo, 'worktree', 'add', '-q', '-b', branch, dir, 'HEAD')
  return tree
}

/** Makes a worktree on the branch `own`: from its tip on the push remote, or else from `base` or the current branch. Its work lands only by a push of that branch. */
async function addOwnWorktree($, root, name, own, base) {
  const steps = await landingFor($)
  const repo = await steps.gitOut(root, 'rev-parse', '--show-toplevel')
  const dir = await freeDir($, repo, name)
  await steps.gitOut(repo, 'fetch', '-q', '--prune', PUSH_REMOTE).catch(() => undefined)
  const [remote] = await steps.existing(repo, `${PUSH_REMOTE}/${own}`)
  const from = remote ?? base ?? (await steps.gitOut(repo, 'symbolic-ref', '--short', 'HEAD'))
  const kept = (await steps.hasLocal(repo, own)) && (await steps.gitOut(repo, 'rev-list', '--count', `refs/heads/${own}`, '--not', from)) !== '0'
  const tree = { repo, path: dir, branch: own, base: from, snapshot: await steps.mainSnapshot(repo), own: true }
  await steps.gitOut(repo, 'worktree', 'add', '-q', '--no-track', kept ? '-b' : '-B', own, dir, from)
  for (const [key, value] of [['remote', PUSH_REMOTE], ['merge', `refs/heads/${own}`]]) await steps.gitOut(repo, 'config', `branch.${own}.${key}`, value)
  return tree
}

/** The writer's worktree with a fresh snapshot, made again on its branch when its work landed: from the main checkout's HEAD, or an own branch from the push remote. */
async function reopenWorktree($, tree) {
  const steps = await landingFor($)
  if (!(await $.fs.exists(tree.path))) {
    const from = tree.own ? ((await steps.existing(tree.repo, `${PUSH_REMOTE}/${tree.branch}`))[0] ?? tree.base) : 'HEAD'
    await steps.gitOut(tree.repo, 'worktree', 'add', '-q', '-b', tree.branch, tree.path, from)
  }
  return { ...tree, snapshot: await steps.mainSnapshot(tree.repo) }
}

async function privateNames($) {
  return (await $.config.list()).find((entry) => entry.key === 'fai.private_names')?.value
}

async function postNote($, text) {
  await $.session.append({ message: { type: 'user', name: 'fai.fork', content: [{ type: 'text', text }] } })
}

/** Sends a member's result to its team, or posts a note to the main session for its own forks and a member whose team is gone. */
async function report($, agent, text) {
  if (agent.owner && (await $.session.send({ to: { agentId: agent.owner }, text })).isDelivered) return
  await postNote($, text)
}

/** Reports a fork's end once its turn ends, after landing a writer's commits. Claude Code sends the answer itself, so a note names only the outcome. A team waits until its members finish, and a team that aborts stops its running members. */
export async function landTurn($, e) {
  const agent = forkOf(e.agentId)
  if (!agent) return
  await saveProgress($, e.agentId, agent, e)
  const running = [...agents.entries()].filter(([, { owner, done }]) => agent.role === 'team' && owner === e.agentId && !done)
  if (running.length && !e.isAborted) return
  agent.done = true
  for (const [name, member] of running) {
    agents.delete(name)
    forks.delete(member.agentId)
    await $.tool.call({ tool: 'TaskStop', task_id: member.agentId }).catch(() => undefined)
  }
  const stopped = running.length ? `\n\nstopped ${running.map(([, { name }]) => name).join(', ')}` : ''
  if (agent.role === 'reader') return report($, agent, `fork ${agent.name} ${e.isAborted ? `failed: ${e.reason}` : 'done'}`)
  const fork = forks.get(e.agentId)
  if (!fork) return
  forks.delete(e.agentId)
  const steps = await landingFor($)
  const first = e.isAborted ? { type: 'fork-failed', reason: e.reason } : { type: 'fork-done' }
  const options = { tree: fork.tree, first, privateNames: await privateNames($) }
  const landing = (queues.get(fork.tree.repo) ?? Promise.resolve()).then(() => steps.landNow(options))
  queues.set(fork.tree.repo, landing.catch(() => undefined))
  const result = await landing.catch((error) => ({ state: 'escalated', reason: error.message }))
  const text = result.state === 'landed' ? `fork ${fork.name} landed${result.sha ? ` ${result.sha}` : ''}${result.note ? `: ${result.note}` : ''}` : `fork ${fork.name} escalated: ${result.reason}`
  await report($, agent, `${text}${stopped}`)
}

const readerMayNot = (tool) => READER_DENIED.includes(tool) || (tool.startsWith('mcp__') && /write/i.test(tool.split('__').slice(2).join('__')))

/** The deny result for a call the calling fork's role does not allow, or none. */
export function forkDenial(e) {
  const role = forkOf(e.agentId)?.role
  if (role === 'reader' && readerMayNot(e.tool)) return { deny: `role reader may not use ${e.tool}. ${UPGRADE_HINT}` }
  if (role && role !== 'team' && FORK_TOOLS.includes(e.tool)) return { deny: `role ${role} may not use ${e.tool}: only the main session and a team fork. ${UPGRADE_HINT}` }
  if (role === 'team' && e.tool === 'mcp__fai__fork' && e.role === 'team') return { deny: 'a team may not fork a team: fork a reader or writer.' }
  if (e.tool === 'mcp__fai__fork' && (e.role ?? 'reader') === 'reader' && (e.branch || e.base)) return { deny: 'role reader takes no branch or base: use role writer or team.' }
}

export function register(on) {
  on('tool.call', { tool: 'mcp__fai__fork' }, async ($, e) => {
    const denied = forkDenial(e)
    if (denied) return denied
    try {
      const owner = teamOf(e.agentId)
      const root = owner ? forkOf(owner).tree.path : await $.session.root()
      const role = e.role ?? 'reader'
      if (e.base && !e.branch) return { result: 'base needs a branch name for the new branch' }
      const tree = role === 'reader' ? undefined : e.branch ? await addOwnWorktree($, root, e.name, e.branch, e.base) : await addWorktree($, root, e.name)
      const prompt = role === 'team' ? `${TEAM_CARD}\n\n${e.task}` : e.task
      const { agentId, model } = await $.agent.spawn({ prompt, cwd: tree?.path ?? root, background: true, description: e.name, ...(tree ? {} : { subagentType: 'fai:reader' }) })
      const eta = await startEta($, { role, model, branch: tree?.branch })
      agents.set(key(owner, e.name), { name: e.name, agentId, role, owner, tree, task: e.task, taskChars: e.task.length, done: false, eta, startedAt: await $.clock.now(), turns: 0, tokens: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 } })
      if (tree) forks.set(agentId, { name: e.name, tree })
      return { result: `started ${e.name} (${agentId})${tree ? ` in ${tree.path} on ${tree.branch}` : ''}` }
    } catch (error) {
      return { result: error.message }
    }
  })
  on('tool.call', { tool: 'mcp__fai__fork_list' }, async ($, e) => {
    if (!e.agentId || e.agentId === 'main') listed = true
    const owner = teamOf(e.agentId)
    const now = await $.clock.now()
    return { result: [...agents.values()].filter((agent) => agent.owner === owner).map((agent) => forkLine(agent, now)).join('\n') || 'no forks' }
  })
  on('tool.call', { tool: 'mcp__fai__fork_resume' }, async ($, e) => {
    const denied = forkDenial(e)
    if (denied) return denied
    try {
      const agent = agents.get(key(teamOf(e.agentId), e.name))
      if (!agent) return { result: `no fork named ${e.name}` }
      if (agent.tree) forks.set(agent.agentId, { name: e.name, tree: await reopenWorktree($, agent.tree) })
      const { isDelivered } = await $.session.send({ to: { agentId: agent.agentId }, text: e.task })
      if (isDelivered) {
        Object.assign(agent, { done: false, task: e.task, taskChars: e.task.length })
        return { result: `sent the task to ${e.name}` }
      }
      forks.delete(agent.agentId)
      return { result: `${e.name} is not running: start a new fork` }
    } catch (error) {
      return { result: error.message }
    }
  })
}
