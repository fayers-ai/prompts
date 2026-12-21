export const meta = {
  name: 'eagle-vision-build-wave',
  description: 'Build one wave of an eagle-vision plan: a git worktree per node, tests, implementation and bounded gate retries, or replay one node whose landing conflicted. land-wave.js lands the passed nodes',
  whenToUse: 'Called by build-plan.js, not by the lead; args = {plan, skill, wave, stamp, resume, rebuild, probeOnly}, plus replay = {id, branch, pkgDir} to rebuild one conflicting node on the merged target; plan is the absolute plan dir (the parent dir on multi-repo plans), skill the absolute eagle-vision skill dir, stamp a new unique string per run, never use resumeFromRunId',
  phases: [
    { title: 'Scout', detail: 'list the wave nodes' },
    { title: 'Setup', detail: 'one probe worktree per dir proves deps, build, smoke and the lint baseline; one node worktree per node, created in parallel' },
    { title: 'Build', detail: 'test writer, implementer, gate fixers' },
    { title: 'Gate', detail: 'sync, deps, build, new-lint check and focus.py check per node' },
    { title: 'Replay', detail: 'save a conflicting node\'s change, reset its branch, re-apply it and gate it again' },
  ],
}

// focus.py scripts puts flows/shared.js here

const PROBE_ONLY = ARGS.probeOnly === true
const RESUME = ARGS.resume === true
const REBUILD = ARGS.rebuild || []
const REPLAY = ARGS.replay
const valid = (value, re) => typeof value === 'string' && re.test(value)
if (REPLAY && !(valid(REPLAY.id, NODE_RE) && valid(REPLAY.branch, /^[A-Za-z0-9._\/-]+$/) && valid(REPLAY.pkgDir, PATH_RE))) throw new Error(`replay must be {id, branch, pkgDir}; got ${JSON.stringify(REPLAY)}`)

const MAX_FIX_ROUNDS = 2
const REPLAY_ATTEMPT = MAX_FIX_ROUNDS + 2
const MAX_TEST_ATTEMPTS = 2
const DEFAULT_BUILD_CAP = 4
const IDLE_LOW = 10
const IDLE_HIGH = 30
const nextBuildCap = (idle, cap, max) => !/^\d+$/.test(idle) ? cap : idle < IDLE_LOW ? Math.max(1, cap - 1) : idle > IDLE_HIGH ? Math.min(max, cap + 1) : cap

const TESTS = obj({ files: STRS, notes: STR, denied: DENIED }, ['files'])
const IMPL = obj({ status: { type: 'string', enum: ['done', 'blocked'] }, note: STR, files: STRS, denied: DENIED }, ['status', 'note'])
const probeOf = dir => ({ dir, name: dir === '.' ? 'ev-probe' : `ev-probe-${dir}` })
const REVIEWER = 'reviewer-opus-medium'
const FILTER = `python3 "${SKILL.replace(/\/[^/]+$/, '')}/pr-review/filter_findings.py"`
const FINDING = obj({ severity: { type: 'integer' }, path: STR, text: STR }, ['severity', 'path', 'text'])
const REVIEW = obj({ verdict: { type: 'string', enum: ['clean', 'findings', 'failed'] }, findings: { type: 'array', items: FINDING }, note: STR, denied: DENIED }, ['verdict', 'findings'])

// ---- Prompt builders, one per role ----

const scoutPrompt = () => focusPrompt(`list the nodes of wave ${WAVE} and preflight the earlier waves (run ${STAMP})`, `${LOGS}/scout`, [`${FOCUS} scout "${PLAN}" --wave ${WAVE} --stamp ${STAMP}`], ['NODE ', 'PRE_', 'SCOUT_'])

const leadPrompt = n => focusPrompt(`check lead plan node ${n.id}, which no agent builds`, `${LOGS}/lead-${n.name}`, [`${FOCUS} lead "${PLAN}" ${n.id} --wave ${WAVE} --stamp ${STAMP}`], ['LEAD_'])

const SETUP_MARKS = ['ROW ', 'ROW_MISSING ', 'SETUP_FAIL ', 'NO_WORKTREE ', 'SYNC_FAIL ']

const setupPrompt = n => focusPrompt(`create the isolated git worktree for plan node ${n.id}`, `${LOGS}/setup-${n.name}`, [`${FOCUS} setup "${PLAN}" ${n.id} --wave ${WAVE} --stamp ${STAMP}`], SETUP_MARKS)

const resumePrompt = n => focusPrompt(`prepare the existing git worktree of plan node ${n.id} for a resumed build`, `${LOGS}/resume-${n.name}`, [`${FOCUS} resume "${PLAN}" ${n.id} --wave ${WAVE} --stamp ${STAMP}${n.done ? ' --done' : ''}${REBUILD.includes(n.id) ? ' --rebuild' : ''}`], SETUP_MARKS)

const testWriterPrompt = (n, retry) => `${COMMON}

Your task: write the acceptance tests for plan node ${n.id} in ${n.pkgDir} (a git worktree). Run "cd ${n.pkgDir} && ${FOCUS} show ${PLAN} ${n.id}" once: it prints the plan, the node brief and its dependencies' outputs. Write only the tests the testing rule keeps, where and how the brief and the package's existing tests say; reuse existing fixtures. Write no test that only checks a literal the source assigns, because the gate's quality step fails such a Python test. Edit only test files in the node's Scope. Use the Edit or Write tool for every file write, never sed -i, heredocs or other shell writes. Do not write implementation code, run builds or tests, or commit. A criterion the node's test command checks without a new test (e.g. a docs-only node) needs none - say which in notes. Return the test files you wrote or changed.${retry ? ` ${retry}` : ''}`

const nodeArgs = (n, attempt) => `"${PLAN}" ${n.id} --wave ${WAVE} --stamp ${STAMP} --attempt ${attempt}`

const testsCheckPrompt = (n, attempt) => focusPrompt(`check that the test writer left a changed or added test file that the node's test command selects, in the worktree of plan node ${n.id} (attempt ${attempt})`, `${LOGS}/tests-${n.name}-${attempt}`, [`${FOCUS} tests ${nodeArgs(n, attempt)}`], ['TESTS_'])

const IDLE = `if [ "$(uname)" = Darwin ]; then echo "GATE_IDLE $(iostat -c 2 -w 1 | awk 'END{print $6}')"; fi`

const gatePrompt = (n, attempt) => focusPrompt(`gate plan node ${n.id} (attempt ${attempt})`, `${LOGS}/gate-${n.name}-${attempt}`, [IDLE, `${FOCUS} gate ${nodeArgs(n, attempt)}`], ['GATE_'])

const probePrompt = p => focusPrompt(`prove the toolchain builds and smoke-tests, and record the lint baseline, in the persistent probe worktree of plan dir ${p.dir}`, `${LOGS}/probe-${p.name}`, [`{ ${FOCUS} probe "${PLAN}" ${p.dir} --wave ${WAVE} --stamp ${STAMP}; echo "GATE_EXIT $?"; }`], ['GATE_'])

const implRules = (n, testRun = '') => `Edit only files in the node's Scope. Use the Edit or Write tool for every file write, never sed -i, heredocs or other shell writes. Minimal diff in the package's existing style; no unrequested comments, refactors or reformatting. Run no build or test except a formatter the plan's Constraints name${testRun}, and the node's lint. Before you return status "done", run the node's lint in one shell call (timeout 600000 ms): cd ${ROOT} && ${FOCUS} lint "${PLAN}" ${n.id} --wave ${WAVE} --stamp ${STAMP}. It first runs the plan's auto-fixes on the files you changed. Exit 0 means no new lint findings. Otherwise fix what the file on its GATE_FAIL line lists, and run it again, at most 3 runs in all. Name each finding you left, and any GATE_STATE line, in note. Do not commit. If the brief lacks a fact you need or contradicts the code, stop and return status "blocked" with the gap in one sentence - do not guess. When done, return status "done" with the files you changed. Load the git-usage skill before your first git add, commit or rebase.`

const implementerPrompt = (n, tests) => `${COMMON}

Your task: implement plan node ${n.id} in ${n.pkgDir} so its acceptance tests pass. Run "cd ${n.pkgDir} && ${FOCUS} show ${PLAN} ${n.id}" once for the plan, the brief and its dependencies' outputs. The test writer wrote: ${tests.files.join(', ') || 'no new tests'}${tests.notes ? ` (${tests.notes})` : ''}. Do not change those tests unless one contradicts its criterion's text; then fix it and say so in note. ${implRules(n)}`

const fixerPrompt = (n, g, round) => `${COMMON}

Your task: fix plan node ${n.id} in ${n.pkgDir}; its ${g.review ? 'review' : 'gate'} failed (fix round ${round} of ${MAX_FIX_ROUNDS}). ${g.review ? `Review findings: ${g.reason}. Fix each in code. Where a finding is wrong, leave the code and say why in note.` : `Failure: ${g.reason}. Full log: ${g.log} (search it, don't read it whole).`} Run "cd ${n.pkgDir} && ${FOCUS} show ${PLAN} ${n.id}" once for the plan, the brief and its dependencies' outputs. Fix the cause in code; change a test only where it contradicts its criterion's text, and say so. ${implRules(n, " and the node's own test command, which show prints")}`

const reviewPrompt = (n, sha, prior) => `${COMMON}

Your task: review commit ${sha} of plan node ${n.id} in ${n.pkgDir} (a git worktree). Its writer ran on another model. Edit no file. Run "cd ${n.pkgDir} && ${FOCUS} show ${PLAN} ${n.id}" once for the plan, the brief and its dependencies' outputs.
1. Run "cd ${n.pkgDir} && ${FILTER} --scope --commit ${sha}" alone and read its whole output, every page (--page N). Never pipe, redirect or cut it.
2. Review that commit against the brief per the pr-review skill's Rules and the Bar of its review-loop.md. Read each changed file in full. Report only bugs, missing tests for the brief's criteria, rule breaks and needless code, never style a linter enforces.${prior ? ` An earlier review found: ${prior.reason}. The fixer said: ${prior.note || 'nothing'}. Check each earlier finding is fixed, or rightly declined, per review-loop.md's Re-review rounds. Pipe a rightly declined one with a "declined" reason.` : ''}
3. Run "${FILTER} --help" for the severity scale. Pipe your findings as a JSON array of {"severity", "likelihood", "path", "text"} through "cd ${n.pkgDir} && ${FILTER} --commit ${sha}", or [] when you found none.
4. Return verdict "clean" with no findings when the script printed [], else verdict "findings" with each item it printed. If a command exited non-zero, return verdict "failed" with its error in note.`

const reopenPrompt = (n, attempt) => focusPrompt(`reopen plan node ${n.id} so its next gate checks the review fixes`, `${LOGS}/reopen-${n.name}-${attempt}`, [`${FOCUS} reopen "${PLAN}" ${n.id}`], ['reopen '])

const replayPrepPrompt = (n, branch, target, patch) => focusPrompt(`save the change of plan node ${n.id}, reset its branch to ${target} and reopen the node for a replay`, `${LOGS}/replayprep-${n.name}`, [`${FOCUS} replay-prep "${PLAN}" ${n.id} --wave ${WAVE} --stamp ${STAMP} --branch ${branch} --patch ${patch}`], ['REPLAY_'])

const replayPrompt = (n, target, patch) => `${COMMON}\n\nYour task: re-apply the change of plan node ${n.id} in ${n.pkgDir} on top of ${target}, which other nodes changed since its build. Run "cd ${n.pkgDir} && ${FOCUS} show ${PLAN} ${n.id}" once for the plan, the brief and its dependencies' outputs. 1. Run: cd ${n.pkgDir} && git apply --3way ${patch} < /dev/null. 2. For each file "cd ${n.pkgDir} && git diff --name-only --diff-filter=U" lists, edit out every conflict so the file keeps both the ${target} change and this node's change as the brief describes, then git add it. 3. Check that "cd ${n.pkgDir} && git diff --check HEAD" reports no conflict markers. Change a test only where it contradicts its criterion's text, and say so in note. If the two changes cannot both stand, return status "blocked" with the conflict in one sentence. ${implRules(n)}`

const cleanupPrompt = (ns, tag, what, probes = false) => focusPrompt(`remove the ${what} where safe`, `${LOGS}/cleanup-${tag}`, ns.map(n => `${FOCUS} cleanup "${PLAN}" ${probes ? n.dir : n.id} --wave ${WAVE} --stamp ${STAMP}${probes ? ' --probes' : ''}`), ['REMOVE', 'KEEP ', 'CLEANUP_'])

// ---- Control flow ----

const stopReason = (r, who) => !r ? `${who} returned nothing` : r.denied ? `denied: ${r.denied}` : `${who} blocked: ${r.note}`
const result = extra => ({ passed: [], escalations: [], failed: [], notReady: [], last: false, probeDirs: [], leadDue: [], touched: [], ...extra })
const gateMarks = r => {
  const m = (marks(r, 'GATE_FAIL')[0] || '').match(/^(.*) (\/\S+)$/)
  return {
    state: marks(r, 'GATE_STATE')[0],
    fail: m && { reason: [m[1], ...marks(r, 'GATE_DETAIL')].join(' | '), log: m[2] },
    pass: marks(r, 'GATE_PASS').find(sha => /^[0-9a-f]{40}$/.test(sha)),
    escalate: marks(r, 'GATE_ESCALATE')[0],
    exit: marks(r, 'GATE_EXIT')[0],
  }
}

let buildCapMax = DEFAULT_BUILD_CAP
let buildCap = DEFAULT_BUILD_CAP
let building = 0
const buildWaiters = []
const wakeBuilds = () => { while (building < buildCap && buildWaiters.length) { building++; buildWaiters.shift()() } }
const adaptBuildCap = r => {
  const idle = marks(r, 'GATE_IDLE').at(-1)
  const next = nextBuildCap(idle, buildCap, buildCapMax)
  if (next === buildCap) return
  log(`build cap ${buildCap} -> ${next} (idle ${idle})`)
  buildCap = next
  wakeBuilds()
}
const withBuildSlot = async run => {
  if (building < buildCap && !buildWaiters.length) building++
  else await new Promise(resolve => buildWaiters.push(resolve))
  try {
    const r = await run()
    if (r?.lines) adaptBuildCap(r)
    return r
  } finally { building--; wakeBuilds() }
}


const setupRows = r => r && {
  rows: r.lines.filter(l => l.startsWith('ROW ')).map(l => {
    const [, , label, path, branch, head, target, ahead, dirty] = l.split(' ')
    return { label, path, branch, head, target, ahead: Number(ahead), dirty: Number(dirty) }
  }),
  failures: r.lines.filter(l => !l.startsWith('ROW ')),
  denied: r.denied,
}

const checkSetup = (n, r) => {
  if (!r || r.denied) return fail(n, 'escalate', r ? `denied: ${r.denied}` : 'setup returned nothing')
  const problems = [...r.failures]
  if (!r.rows.length) problems.push('no checkout rows')
  for (const row of r.rows) if (row.branch === '-' || row.head !== row.target) problems.push(`${row.label} not a fresh branch at the target (${row.branch} ${row.head} vs ${row.target})`)
  if (problems.length) return { ...fail(n, 'escalate', `setup: ${problems.join('; ')}`), rows: r.rows }
  n.pkgDir = r.rows[0].path
  return { ok: true, id: n.id, branch: r.rows[0].branch, rows: r.rows }
}

const checkResume = (n, r) => {
  if (!r || r.denied) return fail(n, 'escalate', r ? `denied: ${r.denied}` : 'resume setup returned nothing')
  if (r.failures.some(f => f.startsWith('NO_WORKTREE'))) return n.done ? { ok: false, id: n.id, status: 'gone' } : fail(n, 'escalate', 'resume: worktree missing')
  const problems = [...r.failures]
  const [row] = r.rows
  if (!row) problems.push('checkout rows missing')
  else if (row.branch === '-') problems.push('worktree not on a node branch')
  else if (n.done && (row.ahead < 1 || row.dirty > 0)) problems.push(`done but ${row.dirty > 0 ? 'still dirty' : 'no commit on branch'}`)
  if (problems.length) return { ...fail(n, 'escalate', `resume: ${problems.join('; ')}`), rows: r.rows }
  n.pkgDir = row.path
  return { ok: true, id: n.id, branch: row.branch, rows: r.rows }
}

const runSetup = (n, prompt, label, check) => call(prompt, { label: `${label}:${n.id}`, phase: 'Setup', agentType: RUNNER, schema: MARKERS }).then(r => check(n, setupRows(r)))
const setupNode = n => runSetup(n, setupPrompt(n), 'setup', checkSetup)
const resumeNode = n => runSetup(n, resumePrompt(n), 'resume', checkResume)
const build = (s, n) => s.ok && s.status !== 'passed' && (!RESUME || REBUILD.includes(n.id))

const writeTests = async (n, s) => {
  let retry = ''
  let last = 'left no changed or added test file in the worktree'
  for (let attempt = 1; attempt <= MAX_TEST_ATTEMPTS; attempt++) {
    const t = await call(testWriterPrompt(n, retry), { label: `tests${attempt}:${n.id}`, phase: 'Build', agentType: 'worker-sonnet-medium', schema: TESTS })
    if (!t || t.denied) return fail(n, 'escalate', t ? `denied: ${t.denied}` : 'test writer returned nothing')
    if (!t.files.length && t.notes) return { ...s, tests: t }
    const c = await withBuildSlot(() => call(testsCheckPrompt(n, attempt), { label: `testscheck${attempt}:${n.id}`, phase: 'Build', agentType: RUNNER, schema: MARKERS }))
    if (!c || c.denied) return fail(n, 'escalate', c ? `denied: ${c.denied}` : 'tests check returned nothing')
    const state = marks(c, 'TESTS_STATE')[0]
    if (state) return fail(n, 'escalate', `tests check state: ${state}`)
    const stop = marks(c, 'TESTS_ESCALATE')[0]
    if (stop) return fail(n, 'escalate', stop)
    if (c.lines.includes('TESTS_COLLECTED')) return { ...s, tests: t }
    const emptyLog = marks(c, 'TESTS_EMPTY')[0] || ''
    const outside = marks(c, 'TESTS_OUTSIDE_SCOPE')[0] || ''
    retry = emptyLog ? `Your previous tests were not selected by the node's test command (log ${emptyLog}; search it, don't read it whole): make the command select them.` : outside ? `Your previous test files are outside the node's Scope (${outside}): put the tests in test files inside the Scope.` : ''
    if (emptyLog) last = `wrote tests the node's test command does not select (log ${emptyLog})`
    else if (outside) last = `wrote test files outside the node's Scope (${outside})`
    else if (c.lines.includes('TESTS_MISSING')) last = 'left no changed or added test file in the worktree'
    else return fail(n, 'escalate', `tests check printed no TESTS_COLLECTED, TESTS_EMPTY, TESTS_OUTSIDE_SCOPE or TESTS_MISSING: ${c.lines.join(' | ') || 'no markers'}`)
  }
  return fail(n, 'failed', `test writer ${last} after ${MAX_TEST_ATTEMPTS} attempts`)
}

const implement = async (n, s) => {
  const f = await call(implementerPrompt(n, s.tests), { label: `impl:${n.id}`, phase: 'Build', agentType: 'worker-sonnet-high', schema: IMPL })
  if (!f || f.denied || f.status !== 'done') return fail(n, 'escalate', stopReason(f, 'implementer'))
  return s
}

const review = async (n, sha, attempt, prior) => {
  const v = await call(reviewPrompt(n, sha, prior), { label: `review${attempt}:${n.id}`, phase: 'Gate', agentType: REVIEWER, schema: REVIEW })
  if (!v || v.denied || v.verdict === 'failed') return { stop: stopReason(v, 'reviewer') }
  if (v.verdict === 'clean' && !v.findings.length) return null
  if (!v.findings.length) return { stop: 'reviewer returned verdict findings without findings' }
  return { review: true, reason: v.findings.map(f => `${f.path} (severity ${f.severity}): ${f.text}`).join(' | '), log: '' }
}

const gateLoop = async (n, s, first = 1) => {
  let last = null
  let prior = null
  for (let round = 0; round <= MAX_FIX_ROUNDS; round++) {
    const attempt = first + round
    const r = await withBuildSlot(() => call(gatePrompt(n, attempt), { label: `gate${attempt}:${n.id}`, phase: 'Gate', agentType: RUNNER, schema: MARKERS }))
    if (!r || r.denied) return fail(n, 'escalate', r ? `denied: ${r.denied}` : 'gate returned nothing')
    const g = gateMarks(r)
    for (const note of marks(r, 'GATE_NOTE')) log(`gate${attempt}:${n.id}: ${note}`)
    if (g.state) return fail(n, 'escalate', `gate state: ${g.state}`)
    if (g.escalate) return fail(n, 'failed', g.escalate)
    if (!g.fail && !g.pass) return fail(n, 'escalate', `gate printed no GATE_PASS, GATE_FAIL or GATE_STATE (output: ${r.lines.join(' | ') || 'no markers'})`)
    const found = g.fail || await review(n, g.pass, attempt, prior)
    if (!found) return { ok: true, id: n.id, status: 'passed', commit: g.pass, branch: s.branch }
    if (found.stop) return fail(n, 'escalate', found.stop)
    last = found
    if (round === MAX_FIX_ROUNDS) break
    if (found.review) {
      const o = await call(reopenPrompt(n, attempt), { label: `reopen${attempt}:${n.id}`, phase: 'Gate', agentType: RUNNER, schema: MARKERS })
      if (!o || o.denied || !o.lines.some(l => l.startsWith('reopen '))) return fail(n, 'escalate', o?.denied ? `denied: ${o.denied}` : `reopen printed no reopen line: ${o?.lines.join(' | ') || 'nothing'}`)
    }
    const f = await withBuildSlot(() => call(fixerPrompt(n, found, round + 1), { label: `fix${round + 1}:${n.id}`, phase: 'Build', agentType: 'worker-sonnet-high', schema: IMPL }))
    if (!f || f.denied || f.status !== 'done') return fail(n, 'escalate', stopReason(f, 'fixer'), found.log)
    if (found.review) prior = { ...found, note: f.note }
  }
  return fail(n, 'failed', `${last.review ? 'review' : 'gate'} still failing after ${MAX_FIX_ROUNDS} fix rounds: ${last.reason}`, last.log)
}

const probeFailure = async p => {
  const r = await withBuildSlot(() => call(probePrompt(p), { label: `probe:${p.dir}`, phase: 'Setup', agentType: RUNNER, schema: MARKERS }))
  if (!r || r.denied) return r ? `denied: ${r.denied}` : 'probe returned nothing'
  const g = gateMarks(r)
  return g.state || (g.fail ? `${g.fail.reason} (log ${g.fail.log})` : g.escalate ? g.escalate : g.exit === '0' ? '' : 'probe did not finish')
}

const replayWave = async () => {
  const n = { ...makeNode(REPLAY.id), pkgDir: REPLAY.pkgDir }
  const patch = `${LOGS}/replay-${n.name}.patch`
  const miss = (cause, saved = ` (change saved in ${patch})`, failed = false) => result({ escalations: [{ what: n.id, reason: cause + saved }], failed: failed ? [n.id] : [] })
  const probed = await probeFailure(probeOf(n.dir))
  if (probed) return miss(`replay probe failed: ${probed}`, '')
  const prep = await call(replayPrepPrompt(n, REPLAY.branch, 'the target branch', patch), { label: `replayprep:${n.id}`, phase: 'Replay', agentType: RUNNER, schema: MARKERS })
  const bad = !prep || prep.denied ? stopReason(prep, 'replay prep') : marks(prep, 'REPLAY_FAIL')[0] || (!marks(prep, 'REPLAY_READY').length && 'no REPLAY_READY')
  if (bad) return miss(`replay prep failed: ${bad}`, '')
  const w = await call(replayPrompt(n, 'the target branch', patch), { label: `replay:${n.id}`, phase: 'Replay', agentType: 'worker-sonnet-high', schema: IMPL })
  if (!w || w.denied || w.status !== 'done') return miss(stopReason(w, 'replay worker'))
  const g = await gateLoop(n, { branch: REPLAY.branch }, REPLAY_ATTEMPT)
  return g.ok ? result({ passed: [{ id: n.id, branch: g.branch, commit: g.commit, pkgDir: n.pkgDir }], touched: [n.dir] }) : miss(`replay gate: ${g.reason}`, undefined, g.status === 'failed')
}
if (REPLAY) return replayWave()

phase('Scout')
const scout = await call(scoutPrompt(), { label: `scout:wave-${WAVE}`, phase: 'Scout', agentType: RUNNER, schema: MARKERS })
const stop = (what, reason) => result({ escalations: [{ what, reason }] })
if (!scout || scout.denied) return stop('scout', scout ? `denied: ${scout.denied}` : 'scout returned nothing')
if (!scout.lines.includes('SCOUT_END')) return stop('scout', `scout script did not finish: ${marks(scout, 'SCOUT_FAIL').join('; ') || 'no SCOUT_END'}`)
const syncFailed = marks(scout, 'PRE_FAIL')
if (syncFailed.length) return stop('preflight', `upstream sync failed in: ${syncFailed.join(', ')}`)
const missing = marks(scout, 'PRE_MISSING')
if (missing.length) return stop('preflight', `done nodes of earlier waves without their commit on the target branch: ${missing.join(', ')}`)
const last = scout.lines.includes('SCOUT_LAST')
const probeDirs = (marks(scout, 'SCOUT_DIRS')[0] || '').split(' ').filter(Boolean)
const nodeLines = marks(scout, 'NODE')
const parsed = nodeLines.map(l => l.match(/^(\S+) (ready|notready) (done|todo)( lead)?$/))
const scoutNodes = parsed.filter(Boolean).map(m => ({ id: m[1], ready: m[2] === 'ready', done: m[3] === 'done', lead: Boolean(m[4]) }))
const badIds = [...nodeLines.filter((_, i) => !parsed[i]), ...scoutNodes.filter(x => !NODE_RE.test(x.id)).map(x => x.id)]
if (!scoutNodes.length || badIds.length) return stop('scout', badIds.length ? `unrecognised NODE lines: ${badIds.join(', ')}` : `no wave ${WAVE}`)
const keep = x => RESUME ? x.done || x.ready : !x.done && x.ready
const skipped = scoutNodes.filter(x => !keep(x))
if (skipped.length) log(`skipping: ${skipped.map(x => `${x.id} (${x.done ? 'done' : 'not ready'})`).join(', ')}`)
const notReady = skipped.filter(x => !x.done).map(x => x.id)
const nodes = scoutNodes.filter(x => keep(x) && !x.lead).map(x => ({ ...makeNode(x.id), done: x.done }))
const leads = scoutNodes.filter(x => x.lead && !x.done && x.ready).map(x => makeNode(x.id))
const leadResults = await Promise.all(leads.map(n => call(leadPrompt(n), { label: `lead:${n.id}`, phase: 'Scout', agentType: RUNNER, schema: MARKERS })))
const leadEscalations = []
const leadDue = []
leads.forEach((n, i) => {
  const r = leadResults[i]
  if (!r || r.denied) leadEscalations.push({ what: n.id, reason: r ? `denied: ${r.denied}` : 'lead check returned nothing' })
  else if (marks(r, 'LEAD_DUE').length) leadDue.push(n.id)
  else if (!marks(r, 'LEAD_DONE').length) leadEscalations.push({ what: n.id, reason: `lead check printed no LEAD_DONE or LEAD_DUE: ${r.lines.join(' | ') || 'no markers'}` })
})
if (!nodes.length) return result({ notReady, last, probeDirs, leadDue, escalations: leadEscalations })
log(`wave ${WAVE}: ${nodes.length} node(s)`)

const cpus = Number(marks(scout, 'SCOUT_CPUS')[0])
if (cpus) { buildCapMax = Math.max(1, Math.floor(cpus / 2)); buildCap = Math.max(1, Math.floor(cpus / 3)) }

const probeReport = await Promise.all([...new Set(nodes.map(n => n.dir))].map(async dir => {
  const p = probeOf(dir)
  const reason = await probeFailure(p)
  log(reason ? `probe failed: ${p.name}: ${reason}` : `probe ok: ${p.name}`)
  return { dir, worktree: p.name, ok: !reason, reason }
}))
if (PROBE_ONLY) return result({ probeOnly: true, probes: probeReport, ok: probeReport.every(p => p.ok) })
const probeReasons = Object.fromEntries(probeReport.filter(p => !p.ok).map(p => [p.dir, p.reason]))

const buildNode = async (s, n) => {
  const tested = build(s, n) ? await writeTests(n, s) : s
  const implemented = build(tested, n) ? await implement(n, tested) : tested
  return implemented.ok && implemented.status !== 'passed' ? gateLoop(n, implemented) : implemented
}

const results = (await pipeline(nodes,
  n => probeReasons[n.dir] ? fail(n, 'probe', `feasibility probe failed for ${n.dir}: ${probeReasons[n.dir]}`) : RESUME ? resumeNode(n) : setupNode(n),
  (s, n) => s.ok && s.status !== 'passed' ? buildNode(s, n) : s,
)).map((r, i) => r || fail(nodes[i], 'escalate', 'a stage threw'))

const byId = Object.fromEntries(nodes.map(n => [n.id, n]))
const escalations = [...leadEscalations, ...results.filter(r => r.status !== 'passed' && r.status !== 'gone').map(r => ({ what: r.id, reason: r.reason, log: r.log }))]
const passed = results.filter(r => r.status === 'passed').map(r => ({ id: r.id, branch: r.branch, commit: r.commit, pkgDir: byId[r.id].pkgDir }))
log(`${passed.length}/${nodes.length} node(s) passed their gate`)
const failed = results.filter(r => r.status === 'failed').map(r => r.id)
return result({ passed, escalations, failed, notReady, last, probeDirs, leadDue, touched: [...new Set(passed.map(p => byId[p.id].dir))].sort() })
