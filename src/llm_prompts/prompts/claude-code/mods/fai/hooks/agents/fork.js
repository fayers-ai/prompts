// Adds the fork, fork_resume and fork_list tools. fork runs a task in a background agent. A reader may not edit files, and a writer works in its own git worktree, and its commits land on the main checkout when its turn ends.
import { makeLanding } from '../../core/landing.js'

const FORK_DESCRIPTION =
  'Run a task in a background agent. A reader works in this repository and may not edit files. A writer works in its own git worktree, and when its turn ends its commits land on this checkout by fast-forward, one landing at a time. The result arrives as a note.'

const FORK_RESUME_DESCRIPTION =
  "Send a new task to a running fork. A writer whose work landed gets its worktree back on its branch from this checkout's HEAD, and its next commits land too."

const FORK_LIST_DESCRIPTION = "List this session's forks, one line each with role, state, and a writer's worktree and branch."

/** The worktree of each writer agent whose work has not landed yet, by agentId. */
const forks = new Map()
/** The agentId of each fork, and its worktree when it is a writer, by name. */
const agents = new Map()
/** The name of each reader fork, by agentId. */
const readers = new Map()
/** The name and task of each fork started, for the watchers' fork source. */
export const forkTasks = () => [...agents].filter(([, { done }]) => !done).map(([name, { task }]) => ({ name, task }))
const finish = (name) => agents.has(name) && (agents.get(name).done = true)
/** The tools a reader may not call, besides MCP tools with "write" in their name. */
const READER_DENIED = ['Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'Agent', 'Task', 'AskUserQuestion', 'mcp__fai__fork', 'mcp__fai__fork_resume']
const UPGRADE_HINT = 'If the task needs this call, reply blocked so your lead can make it or start a writer fork.'
/** The last landing of each repository, so landings run one at a time. */
const queues = new Map()

export async function registerTools($) {
  await $.tool.register({
    name: 'fork',
    description: FORK_DESCRIPTION,
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: 'Short name for the agent and its branch.', pattern: '^[a-z0-9-]{1,24}$' },
        task: { type: 'string', description: 'The self-contained task.' },
        role: { type: 'string', enum: ['reader', 'writer'], description: 'reader (default) or writer.' },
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
const forkLine = ([name, { tree, done }]) =>
  `${name} [${tree ? 'writer' : 'reader'}] ${done ? 'done' : 'running'}${tree ? ` \u00b7 ${tree.path} (${tree.branch})` : ''}`

/** The landing steps, with git run through the mod's process API. */
async function landingFor($) {
  return makeLanding({
    git: async (cwd, args) => {
      const ran = await $.process.run(['git', ...args], { cwd })
      return { code: ran.exitCode, out: ran.stdout + ran.stderr }
    },
    exists: (file) => $.fs.exists(file),
    homedir: await $.env.get('HOME'),
    removeProvided: async (dir) => ({ code: 1, out: `no worktree provider to remove ${dir}` }),
  })
}

/** `<repo>-worktrees/<name>`, or `<name>-<n>` when that directory exists. */
async function freeDir($, repo, name) {
  for (let n = 1; ; n++) {
    const dir = `${repo}-worktrees/${n === 1 ? name : `${name}-${n}`}`
    if (!(await $.fs.exists(dir))) return dir
  }
}

/** Makes a worktree on a new `fork/<name>` branch from the main checkout's HEAD. */
async function addWorktree($, root, name) {
  const steps = await landingFor($)
  const repo = await steps.gitOut(root, 'rev-parse', '--show-toplevel')
  const dir = await freeDir($, repo, name)
  const branch = `fork/${dir.slice(dir.lastIndexOf('/') + 1)}`
  const tree = { repo, path: dir, branch, base: await steps.gitOut(repo, 'symbolic-ref', '--short', 'HEAD'), snapshot: await steps.mainSnapshot(repo) }
  await steps.gitOut(repo, 'worktree', 'add', '-q', '-b', branch, dir, 'HEAD')
  return tree
}

/** The writer's worktree with a fresh snapshot, made again on its branch from the main checkout's HEAD when its work landed. */
async function reopenWorktree($, tree) {
  const steps = await landingFor($)
  if (!(await $.fs.exists(tree.path))) await steps.gitOut(tree.repo, 'worktree', 'add', '-q', '-b', tree.branch, tree.path, 'HEAD')
  return { ...tree, snapshot: await steps.mainSnapshot(tree.repo) }
}

async function privateNames($) {
  return (await $.config.list()).find((entry) => entry.key === 'fai.private_names')?.value
}

async function postNote($, text) {
  await $.session.append({ message: { type: 'user', name: 'fai.fork', content: [{ type: 'text', text }] } })
}

/** Posts a fork's answer as a note once its turn ends, after landing a writer's commits. */
export async function landTurn($, e) {
  const ended = [...agents].find(([, { agentId }]) => agentId === e.agentId)
  if (ended) finish(ended[0])
  if (readers.has(e.agentId)) return postNote($, `fork ${readers.get(e.agentId)} ${e.isAborted ? `failed: ${e.reason}` : `done: ${e.answer ?? ''}`}`)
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
  await postNote($, e.answer ? `${text}\n\n${e.answer}` : text)
}

const readerMayNot = (tool) => READER_DENIED.includes(tool) || (tool.startsWith('mcp__') && /write/i.test(tool.split('__').slice(2).join('__')))

/** The denial of a call a reader agent may not make, or none. */
export const readerDenial = (e) => (readers.has(e.agentId) && readerMayNot(e.tool) ? { deny: `role reader may not use ${e.tool}. ${UPGRADE_HINT}` } : undefined)

export function register(on) {
  on('tool.call', { tool: 'mcp__fai__fork' }, async ($, e) => {
    try {
      const root = await $.session.root()
      const tree = e.role === 'writer' ? await addWorktree($, root, e.name) : undefined
      const { agentId } = await $.agent.spawn({ prompt: e.task, cwd: tree?.path ?? root, background: true, description: e.name, ...(tree ? {} : { subagentType: 'fai:reader' }) })
      agents.set(e.name, { agentId, tree, task: e.task, done: false })
      if (tree) forks.set(agentId, { name: e.name, tree })
      else readers.set(agentId, e.name)
      return { result: `started ${e.name} (${agentId})${tree ? ` in ${tree.path} on ${tree.branch}` : ''}` }
    } catch (error) {
      return { result: error.message }
    }
  })
  on('tool.call', { tool: 'mcp__fai__fork_list' }, async () => ({ result: [...agents].map(forkLine).join('\n') || 'no forks' }))
  on('tool.call', { tool: 'mcp__fai__fork_resume' }, async ($, e) => {
    try {
      const agent = agents.get(e.name)
      if (!agent) return { result: `no fork named ${e.name}` }
      if (agent.tree) forks.set(agent.agentId, { name: e.name, tree: await reopenWorktree($, agent.tree) })
      const { isDelivered } = await $.session.send({ to: { agentId: agent.agentId }, text: e.task })
      if (isDelivered) {
        Object.assign(agent, { done: false, task: e.task })
        return { result: `sent the task to ${e.name}` }
      }
      forks.delete(agent.agentId)
      return { result: `${e.name} is not running: start a new fork` }
    } catch (error) {
      return { result: error.message }
    }
  })
}
