export const meta = {
  name: 'eagle-vision-land-wave',
  description: 'Land the nodes build-wave passed onto the target branch and return the ones that conflict, with a resolver agent per conflict on request, or finish a wave: wave build, check-wave, triage and worktree cleanup',
  whenToUse: 'Called by build-plan.js, not by the lead; args = {plan, skill, stamp, wave, escalated, notReady, last, probeDirs, merged, unmerged, passed, resolve, finish}; plan and skill are absolute paths, passed is build-wave\'s passed list, merged, unmerged and escalated are the loop\'s own lists (an escalation is a string or {what, reason}); returns {conflicts, escalations, due}',
  phases: [
    { title: 'Merge', detail: 'rebase + fast-forward onto the target branch, a resolver per conflict when asked; at the finish the wave build, check-wave per touched dir and worktree cleanup' },
    { title: 'Triage', detail: 'classify red checks; regressions, lint gaps and plan defects escalate' },
  ],
}

// ---- Shared start (build-wave.js and land-wave.js), keep identical ----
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
// ---- Shared end (build-wave.js and land-wave.js), keep identical ----

const list = value => Array.isArray(value) ? value : []
const valid = (value, re) => typeof value === 'string' && re.test(value)
const PASSED = list(ARGS.passed)
const MERGED = list(ARGS.merged)
const UNMERGED = list(ARGS.unmerged)
const ESCALATED = list(ARGS.escalated)
const NOT_READY = list(ARGS.notReady)
const PROBE_DIRS = list(ARGS.probeDirs)
const RESOLVE = ARGS.resolve === true
const NOT_NODES = ['wave', 'scout', 'preflight', 'merge', 'checks', 'cleanup', 'triage']
const bad = [
  ...[...MERGED, ...UNMERGED, ...PASSED.map(p => p?.id)].filter(id => !valid(id, NODE_RE)),
  ...PASSED.filter(p => !valid(p?.branch, /^[A-Za-z0-9._\/-]+$/) || !valid(p?.pkgDir, PATH_RE)).map(p => `${p?.id} branch or pkgDir`),
  ...PROBE_DIRS.filter(d => !valid(d, /^(\.|[a-z0-9-]+)$/)),
]
if (bad.length) throw new Error(`land-wave args hold invalid node ids, branches, paths or dirs: ${bad.join(', ')}`)

const RESOLUTION = obj({ status: { type: 'string', enum: ['resolved', 'skipped'] }, note: STR, files: STRS, denied: DENIED }, ['status', 'note'])
const TRIAGE = obj({ failures: { type: 'array', items: obj({ dir: STR, test: STR, kind: { type: 'string', enum: ['unbuilt', 'regression', 'lint-gap', 'plan-defect'] }, node: STR, laterNode: STR, fix: STR }, ['dir', 'test', 'kind', 'fix']) }, denied: DENIED }, ['failures'])
const probeOf = dir => ({ dir, name: dir === '.' ? 'ev-probe' : `ev-probe-${dir}` })
const dirsOf = ids => [...new Set(ids.map(id => makeNode(id).dir))].sort()

const mergeSteps = touched => ['join', ...touched.map(d => `pkg-${d}`)]

const mergePrompt = (passed, touched, tag) => focusPrompt(`merge wave ${WAVE}'s passed nodes onto the target branch (pass ${tag})`, `${LOGS}/merge-${tag}`, mergeSteps(touched).map(s => `${FOCUS} merge "${PLAN}" ${s} --wave ${WAVE} --stamp ${STAMP} --tag ${tag} --touched ${touched.join(',')} --nodes ${passed.map(r => `${r.id}=${r.branch}`).join(' ')}`), ['MERGE'])

const resolvePrompt = (n, branch, files, target) => `${COMMON}

Your task: rebase branch ${branch} of plan node ${n.id} onto ${target} in ${n.pkgDir}, resolving its conflicts only where safe. A scripted rebase stopped on conflicts in: ${files.join(', ')}. Work only in ${n.pkgDir}: never cd to or change the main checkout of the repo, never merge, never commit except through the rebase.
1. Run: cd ${n.pkgDir} && git rebase ${target} < /dev/null   (if git says a rebase is already in progress, go to step 2)
2. For each file listed by "cd ${n.pkgDir} && git diff --name-only --diff-filter=U": if every conflict hunk is either two independent additions (keep both sides, the HEAD (${target}) side first) or both sides adding names to the same import statement (keep the union of names), resolve it using the Edit tool (never sed -i, heredocs or other shell writes), then git add that file. If any hunk is anything else, run "cd ${n.pkgDir} && git rebase --abort" and return status "skipped" with those files and one sentence why in note.
3. Run: cd ${n.pkgDir} && GIT_EDITOR=true git rebase --continue < /dev/null   - if it stops on a new conflict, repeat step 2.
4. When the rebase finishes, check "cd ${n.pkgDir} && git status --porcelain" prints nothing, and return status "resolved" with the files you edited.
Never use --ours, --theirs, -X, --skip, reset, or checkout of a file.`

const cleanupPrompt = (ns, tag, what, probes = false) => focusPrompt(`remove the ${what} where safe`, `${LOGS}/cleanup-${tag}`, ns.map(n => `${FOCUS} cleanup "${PLAN}" ${probes ? n.dir : n.id} --wave ${WAVE} --stamp ${STAMP}${probes ? ' --probes' : ''}`), ['REMOVE', 'KEEP ', 'CLEANUP_'])

const triagePrompt = (unmapped, red, mergedIds, unmerged) => `${COMMON}

Your task: classify each failure in these wave-${WAVE} checks, which focus.py triage could not map to a node. Read-only: do not edit files or run builds or tests.
${unmapped.map(l => { const [dir, test] = l.split(' '); return `- ${dir}: log ${red.find(c => c.dir === dir)?.log}; test: ${test}` }).join('\n')}
Merged in wave ${WAVE}: ${mergedIds.join(', ')}. Not merged: ${unmerged.join(', ') || 'none'}.
Use "${FOCUS} waves ${PLAN}" and "${FOCUS} show ${PLAN} <node>" for the plan, and the merged code on the target branch of each touched repo. Classify every failing test or error:
- unbuilt: caused by a node of this wave that was not merged; name it in node.
- regression: caused by merged code of this wave; name the node and give the exact fix as file:line plus the change.
- lint-gap: a fast check (lint, format, line length, template lint) fails on merged code of this wave and ${PLAN}/build.sh's ev_lint does not run it; name the node and give the code fix as file:line plus the command to add to ev_lint.
- plan-defect: the failing site (the test, or the file and symbol of a lint, format, type, import or build error) is in the Scope of a node in a later wave, or the plan misses it; name the later node in laterNode and quote its Scope entry in fix.`

const mergeMarks = r => ({
  state: marks(r, 'MERGE_STATE')[0],
  target: marks(r, 'MERGE_TARGET')[0],
  join: marks(r, 'MERGE_JOIN'),
  steps: marks(r, 'MERGE_STEP'),
  merged: marks(r, 'MERGED').map(l => l.split(' ')).filter(([, sha]) => /^[0-9a-f]{40}$/.test(sha)).map(([id, sha]) => ({ id, sha })),
  conflicts: marks(r, 'MERGE_CONFLICT').map(l => l.trim().split(' ')).map(([id, ...files]) => ({ id, files })),
})

const mergePass = async (passed, touched, tag) => {
  const steps = mergeSteps(touched)
  const r = await call(mergePrompt(passed, touched, tag), { label: `merge${tag}:wave-${WAVE}`, phase: 'Merge', agentType: RUNNER, schema: MARKERS })
  if (!r || r.denied) return { merged: [], conflicts: [], stopped: r ? `denied: ${r.denied}` : 'merge returned nothing' }
  const m = mergeMarks(r)
  const unreported = passed.map(p => p.id).filter(id => ![...m.merged, ...m.conflicts].some(x => x.id === id))
  const stopped = m.state ? `merge state: ${m.state}`
    : m.join.length ? `focus.py join changed the plan: ${m.join.join(' | ')}`
    : !m.steps.includes(steps.at(-1)) ? `merge script did not finish (steps done: ${m.steps.join(', ') || 'none'})`
    : unreported.length ? `merge reported no MERGED or MERGE_CONFLICT for: ${unreported.join(', ')}` : ''
  return { ...m, stopped }
}

const runChecks = async touched => {
  const dirs = ['workspace', ...touched]
  const base = `--wave ${WAVE} --stamp ${STAMP} --touched ${touched.join(',')}`
  const cmds = ['wave-build', ...touched.map(d => `cw-${d}`)].map(step => `${FOCUS} checks "${PLAN}" ${step} ${base}`)
  const r = await call(focusPrompt(`run wave ${WAVE}'s wave build and check-wave per touched plan dir`, `${LOGS}/checks`, cmds, ['CHECK_']), { label: `checks:wave-${WAVE}`, phase: 'Merge', agentType: RUNNER, schema: MARKERS })
  if (!r || r.denied) return { checks: [], problem: r ? `denied: ${r.denied}` : 'checks returned nothing' }
  const line = (tag, dir) => marks(r, tag).find(l => l.startsWith(`${dir} `))
  const checks = dirs.flatMap(dir => {
    const hit = line('CHECK_OK', dir) || line('CHECK_FAIL', dir)
    return hit ? [{ dir, ok: !!line('CHECK_OK', dir), log: hit.slice(dir.length + 1), failures: marks(r, 'CHECK_DETAIL').filter(l => l.startsWith(`${dir} `)).map(l => l.slice(dir.length + 1)) }] : []
  })
  const missing = dirs.filter(dir => !checks.some(c => c.dir === dir))
  const state = marks(r, 'CHECK_STATE')[0]
  return { checks, problem: state ? `checks state: ${state}` : missing.length ? `checks did not run for: ${missing.join(', ')}` : '' }
}

const escalations = []
const due = []
let stopped = false
const byId = Object.fromEntries(PASSED.map(p => [p.id, { ...makeNode(p.id), ...p }]))

const land = async () => {
  const touched = dirsOf(PASSED.map(p => p.id))
  let tag = RESOLVE ? 2 : 1
  let merge = await mergePass(PASSED, touched, tag)
  for (const c of RESOLVE && !merge.stopped ? merge.conflicts : []) {
    const f = await call(resolvePrompt(byId[c.id], byId[c.id].branch, c.files, merge.target), { label: `resolve:${c.id}`, phase: 'Merge', agentType: 'worker-sonnet-medium', schema: RESOLUTION })
    if (!f || f.denied) { merge = { ...merge, stopped: `conflict resolver for ${c.id}: ${f ? `denied: ${f.denied}` : 'returned nothing'}` }; break }
    if (f.status === 'skipped') escalations.push({ what: c.id, reason: `resolver skipped: ${f.note}` })
    merge = await mergePass(PASSED, touched, ++tag)
    if (merge.stopped) break
  }
  if (merge.stopped) { stopped = true; escalations.push({ what: 'merge', reason: merge.stopped }) }
  return merge.stopped ? [] : merge.conflicts.map(c => ({ id: c.id, branch: byId[c.id].branch, pkgDir: byId[c.id].pkgDir, files: c.files }))
}

const checkMerged = async () => {
  const checkRun = await runChecks(dirsOf(MERGED))
  if (checkRun.problem) escalations.push({ what: 'checks', reason: checkRun.problem })
  const red = checkRun.checks.filter(c => !c.ok)
  log(`merged ${MERGED.length}; red checks: ${red.map(c => c.dir).join(', ') || 'none'}`)
  const failed = [...new Set(ESCALATED.map(e => e?.what).filter(id => valid(id, NODE_RE) && !NOT_NODES.includes(id) && !MERGED.includes(id)))]
  const mergedNodes = MERGED.map(id => makeNode(id))
  const cleanNodes = [...mergedNodes, ...failed.map(id => makeNode(id))]
  const cleanup = await call(cleanupPrompt(cleanNodes, 'nodes', 'node worktrees of this wave'), { label: `cleanup:wave-${WAVE}`, phase: 'Merge', agentType: RUNNER, schema: MARKERS })
  const uncleaned = cleanup ? cleanNodes.filter(n => !marks(cleanup, 'CLEANUP_STEP').includes(n.name)).map(n => n.name) : []
  if (!cleanup || cleanup.denied || uncleaned.length) escalations.push({ what: 'cleanup', reason: !cleanup ? 'cleanup returned nothing' : cleanup.denied ? `denied: ${cleanup.denied}` : `cleanup script did not finish for: ${uncleaned.join(', ')}` })
  else [...marks(cleanup, 'KEEP').filter(k => mergedNodes.some(n => n.name === k.split(' ')[0])), ...marks(cleanup, 'REMOVE_FAIL')].forEach(k => escalations.push({ what: 'cleanup', reason: `worktree kept: ${k}` }))
  return { red, unmerged: [...UNMERGED, ...failed] }
}

const finishWave = async () => {
  const { red, unmerged } = MERGED.length ? await checkMerged() : { red: [], unmerged: UNMERGED }
  phase('Triage')
  const cmds = [...red.length ? [`${FOCUS} triage "${PLAN}" --wave ${WAVE} --stamp ${STAMP} --merged=${MERGED.join(',')} --unmerged=${unmerged.join(',')}`] : [], `${FOCUS} prs "${PLAN}" --due`]
  const t = await call(focusPrompt(`classify wave ${WAVE}'s red checks and list the PRs due`, `${LOGS}/triage`, cmds, ['TRIAGE', 'PR_OPEN ', 'PR_MERGE ']), { label: `triage:wave-${WAVE}`, phase: 'Triage', agentType: RUNNER, schema: MARKERS })
  if (!t || t.denied) escalations.push({ what: 'triage', reason: t ? `denied: ${t.denied}` : 'triage returned nothing' })
  else {
    const state = marks(t, 'TRIAGE_STATE')[0]
    if (state) escalations.push({ what: 'triage', reason: `triage state: ${state}` })
    escalations.push(...t.lines.filter(l => l.startsWith('TRIAGE regression ') || l.startsWith('TRIAGE plan-defect ')))
    due.push(...t.lines.filter(l => l.startsWith('PR_OPEN ') || l.startsWith('PR_MERGE ')))
    const unmapped = marks(t, 'TRIAGE_UNMAPPED')
    if (unmapped.length) {
      const verdict = await call(triagePrompt(unmapped, red, MERGED, unmerged), { label: `triage-unmapped:wave-${WAVE}`, phase: 'Triage', agentType: 'reasoner-opus-high', schema: TRIAGE })
      if (!verdict || verdict.denied) escalations.push({ what: 'triage', reason: verdict ? `denied: ${verdict.denied}` : 'triage returned nothing' })
      else verdict.failures.filter(f => f.kind !== 'unbuilt').forEach(f => escalations.push({ what: f.node || f.laterNode || f.dir, reason: `${f.kind} in ${f.dir} ${f.test}: ${f.fix}` }))
    }
  }
  if (ESCALATED.length || escalations.length || NOT_READY.length || !ARGS.last) return
  const probeCleanup = await call(cleanupPrompt(PROBE_DIRS.map(probeOf), 'probes', 'probe worktrees', true), { label: `cleanup-probes:wave-${WAVE}`, phase: 'Triage', agentType: RUNNER, schema: MARKERS })
  if (!probeCleanup || probeCleanup.denied) escalations.push({ what: 'cleanup', reason: !probeCleanup ? 'probe cleanup returned nothing' : `denied: ${probeCleanup.denied}` })
  else marks(probeCleanup, 'REMOVE_FAIL').forEach(k => escalations.push({ what: 'cleanup', reason: `probe worktree kept: ${k}` }))
}

phase('Merge')
const conflicts = PASSED.length ? await land() : []
if (ARGS.finish === true) await finishWave()
return { conflicts, escalations, due, stopped }
