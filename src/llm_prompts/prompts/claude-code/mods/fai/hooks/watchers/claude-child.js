// Runs a tool watcher as a headless `claude -p` child that has only its MCP servers and tools, as the runner the mod hands the shared tool watcher code.
import { toolWatcherPrompt } from '../../core/watcher/index.js'

const CHILD_TIMEOUT_MS = 120_000

/** A shell script that writes the first line of its stdin to the file in `$0`, runs the command in its arguments on the rest, and removes the file when it exits or gets a signal. */
const RUN_WITH_CONFIG = 'trap \'rm -f "$0"\' EXIT HUP INT TERM && IFS= read -r config && printf %s "$config" > "$0" && "$@"'

/** The MCP servers of the text of a `~/.claude.json`, or none when it cannot be parsed. */
export const mcpServers = (claudeJson) => {
  try {
    return JSON.parse(claudeJson ?? '').mcpServers ?? {}
  } catch {
    return {}
  }
}

/** The names of the MCP servers a tool watcher's tools name. */
export const toolServers = ({ tools }) => [...new Set(tools.flatMap((tool) => /^mcp__(.+?)__/.exec(tool)?.[1] ?? []))]

/** The child's JSON result, or an empty object when it wrote none. */
const resultOf = (stdout) => {
  try {
    return JSON.parse(stdout) ?? {}
  } catch {
    return {}
  }
}

/** Runs the tool watcher's child and returns its usage, reply text and any failure. A `maxCost` above zero caps the child's spend. */
export async function runClaudeChild($, { watcher, message, maxCost }) {
  const servers = mcpServers(await $.fs.read(`${await $.env.get('HOME')}/.claude.json`).catch(() => undefined))
  const config = { mcpServers: Object.fromEntries(toolServers(watcher).map((name) => [name, servers[name]])) }
  // The env vars that give a login `--bare` reads: an API key or a cloud provider.
  const bare = (
    await Promise.all([
      $.env.get('ANTHROPIC_API_KEY'),
      $.env.get('CLAUDE_CODE_USE_BEDROCK'),
      $.env.get('CLAUDE_CODE_USE_VERTEX'),
      $.env.get('CLAUDE_CODE_USE_FOUNDRY'),
    ])
  ).some(Boolean)
  const argv = (configFile) => [
    'claude',
    '-p',
    bare ? '--bare' : '--restricted',
    '--no-session-persistence',
    '--tools',
    '',
    '--strict-mcp-config',
    '--mcp-config',
    configFile,
    '--allowedTools',
    ...watcher.tools,
    '--model',
    watcher.model,
    '--system-prompt',
    toolWatcherPrompt(watcher),
    '--output-format',
    'json',
    ...(maxCost > 0 ? ['--max-budget-usd', String(maxCost)] : []),
  ]
  // `mktemp` makes a file only this user can read.
  const made = await $.process.run(['mktemp'])
  const file = made.stdout.trim()
  const { exitCode, stdout, stderr } = made.exitCode
    ? made
    : await $.process
        .run(['sh', '-c', RUN_WITH_CONFIG, file, ...argv(file)], { stdin: `${JSON.stringify(config)}\n${message}`, timeoutMs: CHILD_TIMEOUT_MS })
        .finally(() => $.process.run(['rm', '-f', file]))
  const result = resultOf(stdout)
  const { input_tokens: input = 0, output_tokens: output = 0, cache_read_input_tokens: cacheRead = 0, cache_creation_input_tokens: cacheWrite = 0 } = result.usage ?? {}
  const usage = { input, output, cacheRead, cacheWrite, totalTokens: input + output + cacheRead + cacheWrite, cost: { total: result.total_cost_usd ?? 0 } }
  const text = result.result ?? ''
  const failed = exitCode || result.is_error
  return { usage, text, texts: [text], failure: failed ? [result.subtype ?? `exit code ${exitCode}`, stderr.trim()].filter(Boolean).join(': ') : undefined }
}
