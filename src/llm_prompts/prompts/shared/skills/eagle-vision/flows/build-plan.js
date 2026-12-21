export const meta = {
  name: 'eagle-vision-build-plan',
  description: 'Build an eagle-vision plan wave by wave with build-wave and land-wave, replaying each merge conflict through the resolver, past failed and not-ready nodes to the last wave, or until the first other stop',
  whenToUse: 'The one script the lead runs to build a plan; args = {plan, skill, scripts, from, to, stamp}, optionally probeOnly, resume or rebuild (they apply to wave from) and failedFrom (the earliest earlier wave a stop left to rerun); plan, skill and scripts are absolute paths, scripts holds build-wave.js and land-wave.js, stamp a new unique string per run',
}

const ARGS = args !== null && typeof args === 'object' ? args : {}
const { plan: PLAN, skill: SKILL, scripts: SCRIPTS, stamp: STAMP } = ARGS
const FROM = Number(ARGS.from)
const TO = Number(ARGS.to)
const PROBE_ONLY = ARGS.probeOnly === true
const PATH_RE = /^(\/[A-Za-z0-9._-]+)+$/
if (![FROM, TO].every(Number.isInteger) || FROM < 1 || TO < FROM || ![PLAN, SKILL, SCRIPTS].every(p => typeof p === 'string' && PATH_RE.test(p)) || typeof STAMP !== 'string' || !/^[A-Za-z0-9._-]+$/.test(STAMP)) throw new Error(`args must be {plan, skill, scripts, from, to, stamp}, plan, skill and scripts absolute paths, stamp a unique [A-Za-z0-9._-] string; got ${JSON.stringify(args)}`)

const BASE = { plan: PLAN, skill: SKILL }
const UNREADABLE = path => `cannot read ${path}: the plan dir must be under the session's working directory or an added dir (/add-dir)`
const list = value => Array.isArray(value) ? value : []

const call = async (name, childArgs) => {
  const path = `${SCRIPTS}/${name}.js`
  try { return await workflow({ scriptPath: path }, childArgs) } catch (e) { throw { thrown: true, escalation: `${name}.js: ${e.message} (if it could not be read: ${UNREADABLE(path)})`, error: `${name}.js: ${e.message}` } }
}

let wave = FROM
const FAILED_FROM = Number.isInteger(ARGS.failedFrom) && ARGS.failedFrom >= 1 && ARGS.failedFrom < FROM ? ARGS.failedFrom : 0
const carried = { escalations: [], notReady: [], ids: [], from: FAILED_FROM }
const resumeArgs = () => ({ ...BASE, scripts: SCRIPTS, from: wave, to: TO, stamp: STAMP, resume: true, ...(carried.from && carried.from < wave ? { failedFrom: carried.from } : {}) })
const stopped = (stop, extra = {}) => ({ stop, wave, leadDue: [], due: [], ...extra, escalations: [...carried.escalations, ...list(extra.escalations)], notReady: [...carried.notReady, ...list(extra.notReady)], resume: ['done', 'probe'].includes(stop) ? null : resumeArgs() })
const build = (extra, stamp = STAMP) => call('build-wave', { ...BASE, stamp, wave, resume: false, rebuild: [], probeOnly: false, ...extra })

const run = async () => {
  for (wave = FROM; ; wave++) {
    log(`wave ${wave}`)
    const first = wave === FROM
    const built = await build({ resume: first && ARGS.resume === true, rebuild: first ? list(ARGS.rebuild) : [], probeOnly: PROBE_ONLY })
    if (PROBE_ONLY) return stopped('probe', { built })
    const failed = new Set(list(built.failed))
    const state = { escalated: list(built.escalations), notReady: list(built.notReady), last: built.last, probeDirs: built.probeDirs, merged: [], unmerged: [] }
    const stops = state.escalated.filter(e => !failed.has(e?.what))
    const landed = { escalations: [], due: [], stopped: false }
    const land = async (passed, resolve, finish) => {
      const out = await call('land-wave', { ...BASE, stamp: STAMP, wave, ...state, unmerged: [...state.unmerged, ...carried.ids], last: state.last && !carried.from, passed, resolve, finish })
      const raised = list(out.escalations)
      landed.escalations.push(...raised)
      stops.push(...raised)
      landed.due.push(...list(out.due))
      landed.stopped ||= out.stopped === true
      return list(out.conflicts)
    }
    const conflicts = await land(list(built.passed), false, false)
    state.merged = list(built.passed).map(n => n.id).filter(id => !conflicts.some(c => c.id === id))
    state.unmerged = conflicts.map(c => c.id)
    for (const c of conflicts) {
      const replay = await build({ replay: c }, `${STAMP}-${c.id.replace('/', '-')}`)
      const replayed = list(replay.escalations).map(e => ({ ...e, reason: `rebase conflict in ${list(c.files).join(', ')}: ${e.reason}` }))
      state.escalated.push(...replayed)
      if (!list(replay.failed).includes(c.id)) stops.push(...replayed)
      const [g] = list(replay.passed)
      if (!g) { if (!replayed.length) { const none = `replay of ${c.id} built no commit`; state.escalated.push(none); stops.push(none) } continue }
      const again = await land([g], true, false)
      if (landed.stopped) break
      if (again.some(x => x.id === c.id)) { const still = `${c.id} still conflicts after the resolver`; state.escalated.push(still); stops.push(still); continue }
      state.merged.push(c.id)
      state.unmerged = state.unmerged.filter(id => id !== c.id)
    }
    if (!landed.stopped) await land([], false, true)
    const escalations = [...state.escalated, ...landed.escalations]
    const found = { escalations: stops, leadDue: list(built.leadDue), due: landed.due }
    const reason = Object.keys(found).find(key => found[key].length)
    if (reason) return stopped(reason === 'escalations' ? 'escalation' : reason, { escalations, notReady: state.notReady, leadDue: found.leadDue, due: found.due })
    carried.escalations.push(...escalations)
    carried.notReady.push(...state.notReady)
    carried.ids.push(...failed, ...state.unmerged, ...state.notReady)
    if (!carried.from && (escalations.length || state.notReady.length)) carried.from = wave
    if (built.last || wave >= TO) {
      if (!carried.from) return stopped('done')
      wave = carried.from
      return stopped(carried.escalations.length ? 'escalation' : carried.notReady.length ? 'notReady' : 'rerun')
    }
  }
}

try { return await run() } catch (e) {
  if (!e?.thrown) throw e
  return stopped('error', { escalations: [e.escalation], error: e.error })
}
