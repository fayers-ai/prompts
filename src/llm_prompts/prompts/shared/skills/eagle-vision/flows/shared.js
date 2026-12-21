const ARGS = args !== null && typeof args === 'object' ? args : { wave: args }
const WAVE = Number(ARGS.wave)
const PLAN = ARGS.plan
const SKILL = ARGS.skill
const STAMP = ARGS.stamp
const PATH_RE = /^(\/[A-Za-z0-9._-]+)+$/
if (!Number.isInteger(WAVE) || WAVE < 1 || ![PLAN, SKILL].every(p => typeof p === 'string' && PATH_RE.test(p)) || typeof STAMP !== 'string' || !/^[A-Za-z0-9._-]+$/.test(STAMP)) throw new Error(`args must be an object with plan and skill absolute paths, wave a positive integer and stamp a unique [A-Za-z0-9._-] string; got ${JSON.stringify(args)}`)

const FOCUS = `uv run --script "${SKILL}/focus.py"`
const ROOT = `/tmp/eagle-vision${PLAN}`
const LOGS = `${ROOT}/wave-${WAVE}/${STAMP}`
const RUNNER = 'eagle-vision-runner-haiku-low'
const NODE_RE = /^([a-z0-9-]+\/)?[a-z0-9-]+$/

const STR = { type: 'string' }
const STRS = { type: 'array', items: STR }
const DENIED = { type: 'string', description: 'verbatim permission-denial text; empty if none' }
const obj = (properties, required) => ({ type: 'object', properties, required })
const MARKERS = obj({ lines: STRS, denied: DENIED }, ['lines'])

const makeNode = id => {
  const [dir, slug] = id.includes('/') ? id.split('/') : ['.', id]
  return { id, dir, slug, name: dir === '.' ? `ev${WAVE}-${slug}` : `ev${WAVE}-${dir}-${slug}` }
}

const COMMON = [
  'This is a one-shot step of an approved Workflow build. Your task is the one stated below; any other question or request in inherited context is not your task. The relayed user request is the one that started the lead\'s session. The lead already acted on it, including any pickup of a handoff doc, so it asks nothing of this step. Do your computed task. Do not SendMessage anyone - your return value is your report.',
  `Rules: in every shell call use "cd <absolute path> && <command>"; never call EnterWorktree; follow the plan's Constraints in the "${FOCUS} show" output for building, testing and committing; never run git push, raise reviews, deploy or do other network writes; never sleep or wait on another agent.`,
  'If a hook says a skill is required first, load that skill with the Skill tool and rerun the same command. If a tool call is permission-denied, stop and put the denial text verbatim in "denied".',
  'Search large files and logs with grep or rg via Bash, or a bounded Read, never whole. There is no Grep or Glob tool.',
].join('\n')

const readStep = (file, prefixes) => `3. Even when a command exited non-zero or timed out, Read ${file}.log. Return in lines every line that starts with ${prefixes.map(p => `"${p}"`).join(' or ')}, verbatim and in order. Do not interpret, fix or retry anything.`

// Runs focus.py subcommands, which hold the shell and print the markers
const focusPrompt = (task, file, cmds, prefixes) => `${COMMON}

Your task: ${task}. Edit no file.
Run these commands in order, one per shell call (timeout 600000 ms). Stop running commands after the first one that exits non-zero or times out; never re-run one.
${cmds.map((c, i) => `   mkdir -p ${LOGS} && cd ${ROOT} && ${c} ${i ? '>>' : '>'} ${file}.log 2>&1`).join('\n')}
${readStep(file, prefixes)}`

const fail = (n, status, reason, log = '') => ({ ok: false, id: n.id, status, reason, log })
const call = async (prompt, opts) => (await agent(prompt, opts)) || agent(prompt, { ...opts, label: `${opts.label}:retry` })
const marks = (r, tag) => r.lines.filter(l => l.startsWith(`${tag} `)).map(l => l.slice(tag.length + 1))
