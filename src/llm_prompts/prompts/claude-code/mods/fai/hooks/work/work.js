// Adds the work tool to track the user's asks of this session, at most the work cap (maxWork in watchers.json) in progress, lands an ask that waits on its PRs once they all merge, starts an ask that waits on its issues to close it out once they all close, each with a note on the next prompt, refuses a link to an issue, or a start of an ask that links one, while another live session's doing or waiting ask links it, and gives the status shortcut its work groups.
// Tools: work
import { group } from '../../core/status.js'
import { forkTasks } from '../agents/fork.js'
import { heldBy, publish } from './claim.js'

const CONFIG_FILE = new URL('../../watchers.json', import.meta.url).pathname
const DEFAULT_CAP = 3
const KEY_PATTERN = /^[a-z0-9][a-z0-9._-]{0,39}$/
const GITHUB_URL = /^https:\/\/github\.com\/([^/]+\/[^/]+)\/(pull|issues)\/(\d+)/
const GITHUB_REF = /^([^/\s]+\/[^/#\s]+)#(\d+)$/

const rows = []
const notes = []
let cap = DEFAULT_CAP
let pinnedAsks = () => []

const find = (key) => rows.find((row) => row.key === key)
const of = (status) => rows.filter((row) => row.status === status)
const active = () => rows.filter((row) => row.status === 'doing' && !row.closeout).length
const keys = (list) => list.map(({ key }) => key).join(', ')
const line = (row) => `${row.key}: ${row.text}`
const linkLines = (row) => row.links.map(({ ref, kind }) => `  ${kind ?? 'link'} ${ref}`)
const linked = (row, type) => row.links.filter(({ kind }) => kind === type)
const holds = (row) => row.status === 'doing' || row.status === 'waiting'
const heldIssues = () => rows.filter(holds).flatMap((row) => linked(row, 'issue').map(({ ref }) => ({ key: row.key, ref })))

function nextLine() {
  const [next] = of('queued')
  return next && active() < cap ? ` Next queued: ${next.key}. Start it now.` : ''
}

async function gh($, args) {
  try {
    const { exitCode, stdout } = await $.process.run(['gh', ...args], { cwd: await $.session.root() })
    return exitCode === 0 ? JSON.parse(stdout) : undefined
  } catch {
    return undefined
  }
}

/** The state of a GitHub PR or issue, such as OPEN or MERGED, or undefined where gh cannot read it. */
async function readState($, { repo, number, kind }) {
  return (await gh($, [kind === 'pr' ? 'pr' : 'issue', 'view', number, '--repo', repo, '--json', 'state']))?.state
}

async function parseLink($, ref, kind) {
  const url = ref.match(GITHUB_URL)
  const short = url ? [, url[1], url[3]] : ref.match(GITHUB_REF)
  if (!short) return { ref }
  const [, repo, number] = short
  const kinds = url ? [url[2] === 'pull' ? 'pr' : 'issue'] : kind ? [kind] : ['pr', 'issue']
  for (const each of kinds) {
    const link = { ref: `${repo}#${number}`, repo, number, kind: each }
    const state = await readState($, link)
    if (state) return { ...link, state }
  }
  throw new Error(`${ref}: no GitHub ${kinds.join(' or ')} by that ref. Check the ref, or that gh can read the repo.`)
}

function need(key) {
  const row = find(key)
  if (!row) throw new Error(`no ask named ${key}. Add it with work add first.`)
  return row
}

/** Links `link` to `row`, or throws where it is an issue another live session holds. Publishes before it reads, so two sessions never both link one. */
async function claimLink($, row, link) {
  const before = row.links
  row.links = [...before.filter((each) => each.ref !== link.ref), link]
  if (link.kind !== 'issue') return
  try {
    await publish($, heldIssues())
    const refusal = await heldBy($, link.ref)
    if (refusal) throw new Error(refusal)
  } catch (error) {
    row.links = before
    await publish($, heldIssues())
    throw error
  }
}

/** Applies `change`, which starts `row`, or undoes it and throws where another live session holds one of its issues. */
async function claimStart($, row, change) {
  const before = { ...row }
  Object.assign(row, change)
  const issues = linked(row, 'issue')
  if (holds(before) || !issues.length) return
  try {
    await publish($, heldIssues())
    for (const { ref } of issues) {
      const refusal = await heldBy($, ref)
      if (refusal) throw new Error(refusal)
    }
  } catch (error) {
    Object.assign(row, before)
    await publish($, heldIssues())
    throw error
  }
}

async function addWork($, { key, text, ref, kind }) {
  if (!KEY_PATTERN.test(key ?? '')) throw new Error('key must be a short lowercase slug, such as fix-login.')
  if (!text) throw new Error('add needs the text of the ask.')
  const existing = find(key)
  if (existing && existing.status !== 'done') throw new Error(`${key} is already ${existing.status}. Pick another key, or start, done or drop it.`)
  const link = ref ? await parseLink($, ref, kind) : undefined
  const doing = active() < cap
  const busy = of('doing').filter((row) => !row.closeout)
  if (existing) rows.splice(rows.indexOf(existing), 1)
  const row = { key, text, status: doing ? 'doing' : 'queued', links: [] }
  rows.push(row)
  if (link) {
    await claimLink($, row, link).catch((error) => {
      rows.splice(rows.indexOf(row), 1, ...(existing ? [existing] : []))
      throw error
    })
  }
  if (doing) return `started ${key} (${active()}/${cap})`
  return `queued ${key}. Tell the user: We're already working on ${busy.length} things: ${keys(busy)}. I've queued ${key} and will start it when one finishes.`
}

async function startWork($, { key }) {
  const row = need(key)
  if (row.status === 'doing') return `${key} is already doing.`
  if (row.status === 'waiting') {
    Object.assign(row, { status: 'doing', on: undefined, closeout: true })
    return `started ${key} to close it out, outside the cap (${active()}/${cap})`
  }
  if (active() >= cap) throw new Error(`at the cap of ${cap}: finish or wait an ask first. Doing: ${keys(of('doing').filter((each) => !each.closeout))}.`)
  await claimStart($, row, { status: 'doing', closeout: false })
  return `started ${key} (${active()}/${cap})`
}

async function doneWork($, { key }) {
  Object.assign(need(key), { status: 'done', on: undefined })
  return `done ${key}.${nextLine()}`
}

async function dropWork($, { key }) {
  rows.splice(rows.indexOf(need(key)), 1)
  return `dropped ${key}.${nextLine()}`
}

async function waitWork($, { key, on = 'user' }) {
  const row = need(key)
  if (on === 'pr') {
    if (forkTasks().some(({ name }) => name === key)) throw new Error(`${key}: its fork is still running. Wait on the PR once the fork ends.`)
    const prs = linked(row, 'pr')
    const tracked = prs.length ? prs : linked(row, 'issue')
    if (!tracked.length) throw new Error(`${key}: no linked PR or issue. Link it with work link first.`)
    for (const link of tracked) link.state = await readState($, link)
    const states = prs.length ? ['OPEN', 'MERGED'] : ['OPEN']
    const unread = tracked.filter(({ state }) => !states.includes(state))
    if (unread.length) throw new Error(`${key}: ${unread.map(({ ref }) => ref).join(', ')} did not read ${states.join(' or ').toLowerCase()}.`)
    await claimStart($, row, { status: 'waiting', on: 'pr', closeout: false })
    return `${prs.length ? 'waiting on CI, review or merge' : 'waiting on its issues to close'}: ${key}.${nextLine()}`
  }
  if (!pinnedAsks().length) throw new Error(`${key}: no pinned ask is open. Pin the user's decision with the asks tool (action add) first, then call work wait, keep the ask doing with a fork on it, or \`work drop\` it.`)
  await claimStart($, row, { status: 'waiting', on: undefined, closeout: false })
  return `waiting on the user: ${key}.${nextLine()}`
}

async function moveWork($, { key, before }) {
  const row = need(key)
  if (row.status !== 'queued') throw new Error(`${key} is ${row.status}, not queued.`)
  if (before === key) throw new Error(`${key} cannot move before itself.`)
  if (before) need(before)
  rows.splice(rows.indexOf(row), 1)
  const target = before ? find(before) : of('queued')[0]
  rows.splice(target ? rows.indexOf(target) : rows.length, 0, row)
  return `moved ${key} to before ${target?.key ?? 'the end'}.`
}

async function linkWork($, { key, ref, kind }) {
  const row = need(key)
  if (!ref) throw new Error('link needs a ref.')
  const link = await parseLink($, ref, kind)
  await claimLink($, row, link)
  return `linked ${key} to ${link.ref}.`
}

async function unlinkWork($, { key, ref }) {
  const row = need(key)
  const url = ref?.match(GITHUB_URL)
  const short = url ? `${url[1]}#${url[3]}` : ref
  row.links = row.links.filter((each) => each.ref !== short)
  return `unlinked ${ref} from ${key}.`
}

async function listWork($) {
  const live = rows.filter((row) => row.status !== 'done')
  return live.length ? live.flatMap((row) => [`${row.status.toUpperCase()} ${line(row)}`, ...linkLines(row)]).join('\n') : 'no asks'
}

const ACTIONS = ['add', 'start', 'done', 'drop', 'wait', 'move', 'link', 'unlink', 'list']

/** Runs the work action the call names. */
async function runWork($, e) {
  switch (e.action) {
    case 'add':
      return addWork($, e)
    case 'start':
      return startWork($, e)
    case 'done':
      return doneWork($, e)
    case 'drop':
      return dropWork($, e)
    case 'wait':
      return waitWork($, e)
    case 'move':
      return moveWork($, e)
    case 'link':
      return linkWork($, e)
    case 'unlink':
      return unlinkWork($, e)
    case 'list':
      return listWork($, e)
    default:
      return `unknown action ${e.action}. Use one of: ${ACTIONS.join(', ')}.`
  }
}

/** The work header and groups of the status view, with the pinned asks under waiting on you. */
export function workLines(askRows) {
  const waiting = of('waiting')
  return [
    `work ${active()}/${cap}`,
    ...group('doing', of('doing').map(line)),
    ...group('queued', of('queued').map(line)),
    ...group('waiting on you', [...waiting.filter((row) => !row.on).map(line), ...askRows]),
    ...(waiting.some((row) => row.on) ? group('waiting on CI, review or merge', waiting.filter((row) => row.on).map(line)) : []),
  ]
}

/** Ends each ask that waits on its PRs once every linked PR reads merged, or starts one that waits on its issues to close it out once every linked issue reads closed, and starts a note for the next prompt. */
export async function landMerged($) {
  for (const row of of('waiting').filter((each) => each.on === 'pr')) {
    const prs = linked(row, 'pr')
    const tracked = prs.length ? prs : linked(row, 'issue')
    const states = await Promise.all(tracked.map((link) => readState($, link)))
    if (!tracked.length || !states.every((state) => state === (prs.length ? 'MERGED' : 'CLOSED'))) continue
    if (prs.length) {
      Object.assign(row, { status: 'done', on: undefined })
      await publish($, heldIssues())
      notes.push(`work: done ${row.key}, its PRs merged.${nextLine()}`)
    } else {
      Object.assign(row, { status: 'doing', on: undefined, closeout: true })
      notes.push(`work: started ${row.key} to close it out, its issues closed. MUST end it with work done or work drop, or pick up the fix.`)
    }
  }
}

export function addWorkNote(e) {
  return notes.length ? { ...e, context: [...(e.context ?? []), ...notes.splice(0)] } : e
}

export async function registerTools($) {
  try {
    await publish($, heldIssues())
  } catch (error) {
    $.ui.toast(`Cannot clear stale work claims: ${error.message}`)
  }
  try {
    cap = JSON.parse(await $.fs.read(CONFIG_FILE)).maxWork ?? DEFAULT_CAP
  } catch {
    cap = DEFAULT_CAP
  }
  await $.tool.register({
    name: 'work',
    description: `Track the user's asks of this session, at most ${cap} in progress. add <key> <text> starts an ask, or queues it at the cap and returns the line to tell the user. start <key> claims a queued or waiting ask. done <key> ends an ask and names the next queued one. wait <key> marks an ask as blocked on the user while a pinned ask is open (pin it with the asks tool first), or with on pr as waiting only on its linked PRs' CI, review or merge once its fork ended and each PR read open or merged, and ends it once its linked PRs merge. An ask with no linked PR waits on pr for its linked issues, such as an upstream bug, while each reads open, and is started to close it out once they all close. drop <key> removes it. link <key> <ref> [kind] links an ask to a GitHub PR or issue, which must exist, or to any other ticket or URL, and add takes ref too. unlink <key> <ref> removes a link. move <key> [before] puts a queued ask first in the queue, or just before the queued ask named in before. list shows every ask.`,
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ACTIONS },
        key: { type: 'string', description: 'Short slug, such as fix-login. Required except for list' },
        text: { type: 'string', description: 'What the user asked, for add' },
        before: { type: 'string', description: 'The queued ask to move key in front of, for move. Omit to move key first' },
        on: { type: 'string', enum: ['user', 'pr'], description: 'For wait: user (default), or pr when the ask waits only on its PRs, or on its issues where it links no PR' },
        ref: { type: 'string', description: 'For link, unlink and add: a GitHub PR or issue URL, owner/repo#N, or any other ticket or URL' },
        kind: { type: 'string', enum: ['pr', 'issue'], description: 'For link of owner/repo#N: whether N is a PR or an issue. Read from GitHub when left out' },
      },
      required: ['action'],
    },
  })
}

const OPEN_CALL = /\bcontribute\s+open\b/
const REPO_FLAG = /--repo[ =](\S+)/
const OPENED = /#(\d+): opened as a draft/
const ORIGIN = /github\.com[:/]([^/]+\/[^/\s]+?)(?:\.git)?\s*$/

/** The `owner/repo#N` of the PR a `contribute open` call printed, or undefined. */
async function openedPr($, command, output) {
  const number = OPEN_CALL.test(command) ? OPENED.exec(output)?.[1] : undefined
  if (!number) return undefined
  let repo = REPO_FLAG.exec(command)?.[1]
  if (!repo) {
    const { exitCode, stdout } = await $.process.run(['git', 'remote', 'get-url', 'origin'], { cwd: await $.session.root() })
    repo = exitCode === 0 ? ORIGIN.exec(stdout)?.[1] : undefined
  }
  return repo ? `${repo}#${number}` : undefined
}

/** Links a PR that `contribute open` opens to the one doing ask. With none or several doing asks the PR stays unlinked. */
export async function linkOpened($, e) {
  if (e.tool_name !== 'Bash') return
  const ref = await openedPr($, String(e.tool_input?.command ?? ''), String(e.tool_response?.stdout ?? ''))
  const doing = of('doing')
  if (!ref || doing.length !== 1 || doing[0].links.some((link) => link.ref === ref)) return
  doing[0].links.push(await parseLink($, ref, 'pr'))
  $.ui.invalidate('ui.render')
}

/** Registers the work tool's hook. `openAsks` returns the pinned asks that let an ask wait on the user. */
export function register(on, openAsks) {
  pinnedAsks = openAsks
  on('tool.call', { tool: 'mcp__fai__work' }, async ($, e) => {
    try {
      const result = await runWork($, e)
      await publish($, heldIssues())
      $.ui.invalidate('ui.render')
      return { result }
    } catch (error) {
      return { result: error.message }
    }
  })
}
