// Runs the eagle-vision build-wave workflow script against fake agents.
// Usage: node build_wave_harness.mjs <config.json>
// config: { script, args, scenario }; prints { result, error, calls } as JSON, each call with the labels running when it started.
// scenario.shell and scenario.stub map a runner label (or its part before ":") to the marker
// lines the script would print, or to a list of such lists for successive calls.
// shell replaces every runner script (an unmapped label is an error), stub only the mapped labels.
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor

const { script, args, scenario = {} } = JSON.parse(readFileSync(process.argv[2], 'utf8'))
const source = readFileSync(script, 'utf8').replace('export const meta', 'const meta')
const calls = []
const errors = []

const exec = command => new Promise(resolve => {
  spawn('bash', ['-c', command], { stdio: 'ignore' })
    .on('error', () => resolve(1))
    .on('close', code => resolve(code ?? 1))
})

const replayed = {}

const scriptedKey = (label, replies) => [label, label.split(':')[0]].find(k => k in replies)

const scripted = (label, replies) => {
  const key = scriptedKey(label, replies)
  if (key === undefined) throw new Error(`runner call without scripted lines: ${label}`)
  const reply = replies[key]
  if (!Array.isArray(reply[0])) return reply
  replayed[key] = (replayed[key] ?? -1) + 1
  return reply[Math.min(replayed[key], reply.length - 1)]
}

const runner = async (prompt, label) => {
  const prefixes = [...prompt.match(/starts with (.*), verbatim/)[1].matchAll(/"([^"]*)"/g)].map(m => m[1])
  const replies = scenario.shell ?? (scriptedKey(label, scenario.stub ?? {}) === undefined ? null : scenario.stub)
  if (replies) return { lines: scripted(label, replies).filter(l => prefixes.some(p => l.startsWith(p))) }
  const commands = [...prompt.matchAll(/^ {3}(cd \S+ && .*)$/gm)].map(m => m[1])
  const file = prompt.match(/to (\S+\.sh) with the Write tool/)?.[1]
  const log = file ? file.replace(/\.sh$/, '.log') : commands[0].match(/ (\S+\.log) 2>&1$/)[1]
  mkdirSync(dirname(log), { recursive: true })
  if (file) writeFileSync(file, `${prompt.slice(prompt.indexOf('\n\n', prompt.indexOf('3. Even when')) + 2)}\n`)
  for (const command of commands) if (await exec(command) !== 0) break
  const lines = existsSync(log) ? readFileSync(log, 'utf8').split('\n').filter(l => prefixes.some(p => l.startsWith(p))) : []
  return { lines }
}

const writeFiles = (dir, files = {}) => {
  for (const [rel, content] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, rel)), { recursive: true })
    writeFileSync(join(dir, rel), content)
  }
  return Object.keys(files)
}

const worker = (label, prompt) => {
  const kind = label.match(/^[a-z]+/)[0]
  if (kind === 'resolve') return { status: 'skipped', note: 'cannot resolve' }
  if (kind === 'triage') return scenario.triage || { failures: [] }
  const [, id, pkgDir] = prompt.match(/plan node (\S+) in (\/[^\s;,()]+)/)
  const slug = id.split('/').pop()
  const defaults = { tests: { [`tests/test_${slug}.py`]: 'ok\n' }, impl: { [`src/${slug}.txt`]: 'impl\n' }, fix: {} }
  const spec = scenario[kind]?.[slug] || {}
  const files = writeFiles(pkgDir, spec.files || defaults[kind])
  return kind === 'tests' ? { files, notes: spec.notes } : { status: spec.status || 'done', note: spec.note || '', files }
}

const active = new Set()

const agent = async (prompt, opts) => {
  calls.push({ label: opts.label, agentType: opts.agentType, prompt, overlaps: [...active] })
  active.add(opts.label)
  try {
    await new Promise(resolve => setImmediate(resolve))
    return opts.agentType === 'eagle-vision-runner-haiku-low' ? await runner(prompt, opts.label) : worker(opts.label, prompt)
  } finally { active.delete(opts.label) }
}

const pipeline = (items, first, ...rest) => Promise.all(items.map(async item => {
  try {
    let previous = await first(item)
    for (const stage of rest) previous = await stage(previous, item)
    return previous
  } catch (e) {
    errors.push(String(e.stack))
    return null
  }
}))

const output = {}
try {
  output.result = await new AsyncFunction('args', 'agent', 'pipeline', 'phase', 'log', source)(args, agent, pipeline, () => {}, () => {})
} catch (e) {
  output.error = e.message
}
process.stdout.write(JSON.stringify({ ...output, errors, calls }))
